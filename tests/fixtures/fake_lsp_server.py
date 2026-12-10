#!/usr/bin/env python3
"""A tiny LSP server used by tests: one diagnostic and canned answers."""

from __future__ import annotations

import json
import os
import sys

_STATE: dict[str, str] = {}
_LOG = os.environ.get("FAKE_LSP_LOG")


def _log(message: str) -> None:
    if _LOG:
        with open(_LOG, "a", encoding="utf-8") as handle:
            handle.write(message + "\n")


def _read_message():
    length = None
    while True:
        line = sys.stdin.buffer.readline()
        if not line:
            return None
        text = line.decode("ascii", errors="replace").strip()
        if not text:
            break
        key, _, value = text.partition(":")
        if key.lower() == "content-length":
            length = int(value.strip())
    if length is None:
        return None
    body = sys.stdin.buffer.read(length)
    return json.loads(body.decode("utf-8"))


def _write_message(payload) -> None:
    body = json.dumps(payload).encode("utf-8")
    sys.stdout.buffer.write(
        f"Content-Length: {len(body)}\r\n\r\n".encode("ascii") + body
    )
    sys.stdout.buffer.flush()


def _respond(request_id, result) -> None:
    _write_message({"jsonrpc": "2.0", "id": request_id, "result": result})


def _notify(method, params) -> None:
    _write_message({"jsonrpc": "2.0", "method": method, "params": params})


def _diagnostics(uri: str) -> None:
    _notify(
        "textDocument/publishDiagnostics",
        {
            "uri": uri,
            "diagnostics": [
                {
                    "range": {
                        "start": {"line": 0, "character": 0},
                        "end": {"line": 0, "character": 1},
                    },
                    "severity": 1,
                    "source": "fake",
                    "message": "undefined name 'x'",
                }
            ],
        },
    )


def main() -> int:
    while True:
        message = _read_message()
        if message is None:
            return 0
        method = message.get("method")
        request_id = message.get("id")
        params = message.get("params") or {}
        _log(str(method))
        if method == "initialize":
            _respond(
                request_id,
                {
                    "capabilities": {
                        "textDocumentSync": 1,
                        "hoverProvider": True,
                        "definitionProvider": True,
                        "referencesProvider": True,
                        "documentSymbolProvider": True,
                    }
                },
            )
        elif method == "initialized":
            pass
        elif method == "textDocument/didOpen":
            document = params.get("textDocument") or {}
            uri = document.get("uri", "")
            _STATE[uri] = document.get("text", "")
            _diagnostics(uri)
        elif method == "textDocument/didChange":
            document = params.get("textDocument") or {}
            uri = document.get("uri", "")
            changes = params.get("contentChanges") or []
            if changes and isinstance(changes[0], dict):
                _STATE[uri] = str(changes[0].get("text", ""))
            _diagnostics(uri)
        elif method == "textDocument/hover":
            _respond(
                request_id,
                {"contents": {"kind": "markdown", "value": "fake hover"}},
            )
        elif method == "textDocument/definition":
            uri = (params.get("textDocument") or {}).get("uri", "")
            # Echo the position back: a client that forgets to convert from
            # 1-based arguments to 0-based protocol coordinates is visible here.
            position = params.get("position") or {}
            line = int(position.get("line", 0))
            character = int(position.get("character", 0))
            _respond(
                request_id,
                [
                    {
                        "uri": uri,
                        "range": {
                            "start": {"line": line, "character": character},
                            "end": {"line": line, "character": character + 1},
                        },
                    }
                ],
            )
        elif method == "textDocument/references":
            uri = (params.get("textDocument") or {}).get("uri", "")
            _respond(
                request_id,
                [
                    {
                        "uri": uri,
                        "range": {
                            "start": {"line": 2, "character": 0},
                            "end": {"line": 2, "character": 4},
                        },
                    },
                    {
                        "uri": uri,
                        "range": {
                            "start": {"line": 3, "character": 0},
                            "end": {"line": 3, "character": 4},
                        },
                    },
                ],
            )
        elif method == "textDocument/documentSymbol":
            uri = (params.get("textDocument") or {}).get("uri", "")
            _respond(
                request_id,
                [
                    {
                        "name": "main",
                        "kind": 12,
                        "range": {
                            "start": {"line": 0, "character": 0},
                            "end": {"line": 4, "character": 0},
                        },
                        "selectionRange": {
                            "start": {"line": 0, "character": 4},
                            "end": {"line": 0, "character": 8},
                        },
                    }
                ],
            )
        elif method == "shutdown":
            _respond(request_id, None)
        elif method == "exit":
            return 0
        elif request_id is not None:
            _respond(request_id, None)


if __name__ == "__main__":
    raise SystemExit(main())
