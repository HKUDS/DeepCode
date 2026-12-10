"""Minimal LSP client for the coding agent.

The transport is JSON-RPC 2.0 over stdio with ``Content-Length`` framing, the
protocol every language server implements. The client owns one long-lived
server process per language, opens documents lazily, and exposes the small
set of requests a coding agent needs: diagnostics, hover, definition,
references and document symbols.

It is deliberately small: no workspace indexing, no completion, no rename.
Those need editor-side UX and are not worth a server round-trip from an
agent tool. Servers that are not installed simply make their language
unavailable; the tool reports that instead of failing the run.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from core.agent_runtime.processes import start_process_group, terminate_process_tree

_DEFAULT_TIMEOUT_S = 8.0
_DIAGNOSTIC_WAIT_S = 3.0
_MAX_BODY_BYTES = 10_000_000


def _uri_key(uri: str) -> str:
    """A canonical key for a document URI.

    Servers do not agree on spelling: we open ``file:///C:/x.py`` and pyright
    publishes ``file:///c%3A/x.py``. Keyed by the raw string, the diagnostics
    simply never match the file. Compare the decoded path instead.
    """

    parsed = urlparse(uri)
    path = unquote(parsed.path)
    if len(path) > 2 and path[0] == "/" and path[2] == ":":
        path = path[1:]
    return os.path.normcase(path).replace("\\", "/")


def _which(command: str) -> str | None:
    """Resolve a language-server executable.

    ``PATH`` first, then the directory of the running interpreter: a server
    installed into the project's virtualenv is not on ``PATH`` when the CLI is
    launched from elsewhere, and "not installed" is the wrong answer for a
    binary that is plainly there.
    """

    found = shutil.which(command)
    if found is not None:
        return found
    beside = Path(sys.executable).parent
    for name in (command, f"{command}.exe", f"{command}.cmd", f"{command}.bat"):
        candidate = beside / name
        if candidate.is_file():
            return str(candidate)
    return None


class LSPError(RuntimeError):
    """A server or transport failure the tool should report, not raise."""


@dataclass(frozen=True, slots=True)
class LSPServer:
    """One language-server command and the files it owns."""

    name: str
    command: tuple[str, ...]
    language_id: str
    extensions: tuple[str, ...]


def default_servers() -> list[LSPServer]:
    """The common servers, in preference order per language."""

    return [
        LSPServer(
            "pyright",
            ("pyright-langserver", "--stdio"),
            "python",
            (".py", ".pyi"),
        ),
        LSPServer(
            "pylsp",
            ("pylsp",),
            "python",
            (".py", ".pyi"),
        ),
        LSPServer(
            "typescript",
            ("typescript-language-server", "--stdio"),
            "typescript",
            (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"),
        ),
        LSPServer(
            "gopls",
            ("gopls",),
            "go",
            (".go",),
        ),
        LSPServer(
            "rust-analyzer",
            ("rust-analyzer",),
            "rust",
            (".rs",),
        ),
        LSPServer(
            "clangd",
            ("clangd",),
            "cpp",
            (".c", ".h", ".cc", ".cpp", ".cxx", ".hpp", ".hxx"),
        ),
        LSPServer(
            "jdtls",
            ("jdtls",),
            "java",
            (".java",),
        ),
    ]


def _uri_for(path: Path) -> str:
    return path.resolve().as_uri()


def _path_for(uri: str) -> Path:
    parsed = urlparse(uri)
    if parsed.scheme != "file":
        return Path(uri)
    path = unquote(parsed.path)
    if os.name == "nt" and path.startswith("/") and path[2:3] == ":":
        path = path[1:]
    return Path(path)


def _range_start(value: Any) -> tuple[int, int]:
    """``(line, character)`` from an LSP Range/Location, one-based for display."""
    if not isinstance(value, dict):
        return 1, 1
    start = value.get("start")
    if not isinstance(start, dict):
        return 1, 1
    line = start.get("line")
    character = start.get("character")
    return (
        int(line) + 1 if isinstance(line, int) else 1,
        int(character) + 1 if isinstance(character, int) else 1,
    )


class LSPClient:
    """One stdio language-server process."""

    def __init__(
        self,
        server: LSPServer,
        workspace: Path,
        *,
        timeout_s: float = _DEFAULT_TIMEOUT_S,
    ) -> None:
        self.server = server
        self.workspace = workspace.resolve()
        self.timeout_s = timeout_s
        self._process: asyncio.subprocess.Process | None = None
        self._reader_task: asyncio.Task[None] | None = None
        self._pending: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._next_id = 1
        self._diagnostics: dict[str, list[dict[str, Any]]] = {}
        self._diagnostic_events: dict[str, asyncio.Event] = {}
        self._opened: set[str] = set()
        self._versions: dict[str, int] = {}
        self._last_text: dict[str, str] = {}
        self._closed = False

    async def start(self) -> None:
        if self._process is not None:
            return
        command = list(self.server.command)
        resolved = _which(command[0])
        if resolved is None:
            raise LSPError(f"language server {command[0]!r} is not installed")
        # Launch the resolved path: a server found beside the interpreter is
        # not on ``PATH``, and CreateProcess does not search the venv.
        command[0] = resolved
        try:
            process = await start_process_group(
                *command,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                cwd=str(self.workspace),
            )
        except OSError as exc:
            raise LSPError(f"could not start {command[0]}: {exc}") from exc
        self._process = process
        self._reader_task = asyncio.create_task(self._read_loop())
        try:
            await self._request(
                "initialize",
                {
                    "processId": os.getpid(),
                    "rootUri": _uri_for(self.workspace),
                    "workspaceFolders": [
                        {"uri": _uri_for(self.workspace), "name": self.workspace.name}
                    ],
                    "capabilities": {
                        "workspace": {
                            "workspaceFolders": True,
                            "configuration": True,
                        },
                        "textDocument": {
                            "synchronization": {"didSave": True},
                            "hover": {"contentFormat": ["markdown", "plaintext"]},
                            "definition": {"linkSupport": True},
                            "references": {},
                            "documentSymbol": {
                                "hierarchicalDocumentSymbolSupport": True
                            },
                            "publishDiagnostics": {"relatedInformation": True},
                        },
                    },
                    "clientInfo": {
                        "name": "deepcode",
                        "version": f"{sys.version_info.major}.{sys.version_info.minor}",
                    },
                },
            )
            await self._notify("initialized", {})
        except Exception:
            await self.close()
            raise

    async def _read_loop(self) -> None:
        process = self._process
        if process is None or process.stdout is None:
            return
        try:
            while True:
                headers: dict[str, str] = {}
                while True:
                    line = await process.stdout.readline()
                    if not line:
                        return
                    text = line.decode("ascii", errors="replace").strip()
                    if not text:
                        break
                    key, _, value = text.partition(":")
                    headers[key.strip().lower()] = value.strip()
                length_text = headers.get("content-length", "")
                if not length_text.isdigit():
                    continue
                length = int(length_text)
                if length <= 0 or length > _MAX_BODY_BYTES:
                    continue
                body = await process.stdout.readexactly(length)
                message = json.loads(body.decode("utf-8", errors="replace"))
                if isinstance(message, list):
                    for item in message:
                        await self._dispatch(item)
                else:
                    await self._dispatch(message)
        except (asyncio.CancelledError, asyncio.IncompleteReadError, OSError):
            return
        except (ValueError, TypeError):
            return
        finally:
            for future in self._pending.values():
                if not future.done():
                    future.set_exception(LSPError("language server closed"))
            self._pending.clear()

    async def _dispatch(self, message: Any) -> None:
        if not isinstance(message, dict):
            return
        if "id" in message and ("result" in message or "error" in message):
            future = self._pending.pop(message["id"], None)
            if future is not None and not future.done():
                future.set_result(message)
            return
        method = message.get("method")
        if method == "textDocument/publishDiagnostics":
            params = message.get("params")
            if not isinstance(params, dict):
                return
            uri = _uri_key(str(params.get("uri") or ""))
            diagnostics = params.get("diagnostics")
            self._diagnostics[uri] = (
                [item for item in diagnostics if isinstance(item, dict)]
                if isinstance(diagnostics, list)
                else []
            )
            event = self._diagnostic_events.setdefault(uri, asyncio.Event())
            event.set()
            return
        if "id" in message and isinstance(method, str):
            await self._respond_to_server(message)

    async def _respond_to_server(self, message: dict[str, Any]) -> None:
        method = message.get("method")
        if method == "workspace/configuration":
            params = message.get("params")
            items = params.get("items") if isinstance(params, dict) else None
            result = [None for _ in items] if isinstance(items, list) else []
        elif method == "workspace/workspaceFolders":
            result = [{"uri": _uri_for(self.workspace), "name": self.workspace.name}]
        else:
            result = None
        await self._send({"jsonrpc": "2.0", "id": message.get("id"), "result": result})

    async def _send(self, payload: dict[str, Any]) -> None:
        process = self._process
        if process is None or process.stdin is None:
            raise LSPError("language server is not running")
        encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        process.stdin.write(
            f"Content-Length: {len(encoded)}\r\n\r\n".encode("ascii") + encoded
        )
        await process.stdin.drain()

    async def _notify(self, method: str, params: dict[str, Any]) -> None:
        await self._send({"jsonrpc": "2.0", "method": method, "params": params})

    async def _request(
        self, method: str, params: dict[str, Any], *, timeout_s: float | None = None
    ) -> Any:
        request_id = self._next_id
        self._next_id += 1
        future: asyncio.Future[dict[str, Any]] = (
            asyncio.get_running_loop().create_future()
        )
        self._pending[request_id] = future
        await self._send(
            {
                "jsonrpc": "2.0",
                "id": request_id,
                "method": method,
                "params": params,
            }
        )
        try:
            response = await asyncio.wait_for(
                future, timeout=timeout_s or self.timeout_s
            )
        except asyncio.TimeoutError as exc:
            self._pending.pop(request_id, None)
            raise LSPError(
                f"{self.server.name} did not answer {method} within "
                f"{timeout_s or self.timeout_s:g}s"
            ) from exc
        if "error" in response:
            error = response.get("error")
            message = error.get("message") if isinstance(error, dict) else error
            raise LSPError(f"{self.server.name} {method} failed: {message}")
        return response.get("result")

    async def did_open(self, path: Path) -> None:
        uri = _uri_for(path)
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise LSPError(f"could not read {path}: {exc}") from exc
        if self._last_text.get(uri) == text:
            return
        self._last_text[uri] = text
        version = self._versions.get(uri, 0) + 1
        self._versions[uri] = version
        if uri not in self._opened:
            await self._notify(
                "textDocument/didOpen",
                {
                    "textDocument": {
                        "uri": uri,
                        "languageId": self.server.language_id,
                        "version": version,
                        "text": text,
                    }
                },
            )
            self._opened.add(uri)
            return
        await self._notify(
            "textDocument/didChange",
            {
                "textDocument": {"uri": uri, "version": version},
                "contentChanges": [{"text": text}],
            },
        )

    async def diagnostics(self, path: Path) -> list[dict[str, Any]]:
        uri = _uri_key(_uri_for(path))
        await self.did_open(path)
        event = self._diagnostic_events.setdefault(uri, asyncio.Event())
        try:
            await asyncio.wait_for(event.wait(), timeout=_DIAGNOSTIC_WAIT_S)
        except asyncio.TimeoutError:
            return []
        event.clear()
        return list(self._diagnostics.get(uri, []))

    async def hover(self, path: Path, line: int, character: int) -> Any:
        await self.did_open(path)
        return await self._request(
            "textDocument/hover",
            {
                "textDocument": {"uri": _uri_for(path)},
                "position": {"line": line, "character": character},
            },
        )

    async def definition(self, path: Path, line: int, character: int) -> Any:
        await self.did_open(path)
        return await self._request(
            "textDocument/definition",
            {
                "textDocument": {"uri": _uri_for(path)},
                "position": {"line": line, "character": character},
            },
        )

    async def references(self, path: Path, line: int, character: int) -> Any:
        await self.did_open(path)
        return await self._request(
            "textDocument/references",
            {
                "textDocument": {"uri": _uri_for(path)},
                "position": {"line": line, "character": character},
                "context": {"includeDeclaration": True},
            },
        )

    async def symbols(self, path: Path) -> Any:
        await self.did_open(path)
        return await self._request(
            "textDocument/documentSymbol",
            {"textDocument": {"uri": _uri_for(path)}},
        )

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        process = self._process
        if process is not None and process.returncode is None:
            try:
                await self._request("shutdown", {}, timeout_s=1.0)
                await self._notify("exit", {})
            except Exception:
                pass
            await terminate_process_tree(process)
        if self._reader_task is not None:
            self._reader_task.cancel()
            try:
                await self._reader_task
            except (asyncio.CancelledError, Exception):
                pass
        self._process = None


class LSPManager:
    """Lazily start one server per language for a workspace."""

    def __init__(
        self,
        workspace: str | Path,
        servers: list[LSPServer] | None = None,
    ) -> None:
        self.workspace = Path(workspace).resolve()
        self._servers = list(servers if servers is not None else default_servers())
        self._clients: dict[str, LSPClient] = {}
        self._lock = asyncio.Lock()

    def available(self) -> bool:
        return any(_which(server.command[0]) for server in self._servers)

    def server_for(self, path: Path) -> LSPServer | None:
        name = path.name
        matches = [
            server
            for server in self._servers
            if any(name.endswith(extension) for extension in server.extensions)
        ]
        if not matches:
            return None
        matches.sort(
            key=lambda server: max(
                len(extension)
                for extension in server.extensions
                if name.endswith(extension)
            ),
            reverse=True,
        )
        return matches[0]

    async def client_for(self, path: Path) -> LSPClient | None:
        server = self.server_for(path)
        if server is None:
            return None
        if _which(server.command[0]) is None:
            return None
        async with self._lock:
            client = self._clients.get(server.name)
            if client is None:
                client = LSPClient(server, self.workspace)
                await client.start()
                self._clients[server.name] = client
            return client

    async def close(self) -> None:
        clients = list(self._clients.values())
        self._clients.clear()
        for client in clients:
            await client.close()


__all__ = [
    "LSPClient",
    "LSPError",
    "LSPManager",
    "LSPServer",
    "default_servers",
]
