"""Same-origin browser assets and bounded, authenticated workspace transfers."""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import json
import os
import re
import secrets
import stat
from pathlib import Path
from urllib.parse import quote

from aiohttp import web

from app_server.browser_auth import BrowserAuth
from core.application.errors import ApplicationError
from core.private_storage import ensure_private_file
from core.version import __version__

ASSET_DIRECTORY = Path(__file__).with_name("web_assets")
MAX_UPLOAD = 10 * 1024 * 1024
MAX_UPLOADS = 64 * 1024 * 1024
MAX_DOWNLOAD = 32 * 1024 * 1024
# Inside the workspace, where the tools can read them, but apart from the
# project's own files.
UPLOAD_FOLDER = (".deepcode", "uploads")
UPLOAD_NAME = re.compile(r"deepcode-upload-[0-9a-f]{24}-")


def read_web_build(assets: Path = ASSET_DIRECTORY) -> dict | None:
    try:
        value = json.loads((assets / "web-build.json").read_text())
        if value.get("version") != __version__ or not isinstance(
            value.get("buildId"), str
        ):
            return None
        return value
    except (OSError, ValueError, AttributeError):
        return None


async def _file_io(function, *args):
    """Finish the current descriptor operation before cancellation closes it."""
    task = asyncio.create_task(asyncio.to_thread(function, *args))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        await task
        raise


def _open_uploads(root: Path) -> tuple[Path, int | None]:
    """The upload folder, and a descriptor of it where the system has those.

    A repository can ship either part as a link, and files would then be
    written and deleted wherever it points, so a link is refused.
    """
    folder = root.joinpath(*UPLOAD_FOLDER)
    directory = None
    try:
        if os.open in os.supports_dir_fd:
            flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
            directory = os.open(root, flags)
            for name in UPLOAD_FOLDER:
                parent = directory
                with contextlib.suppress(FileExistsError):
                    os.mkdir(name, dir_fd=parent)
                directory = os.open(name, flags, dir_fd=parent)
                os.close(parent)
        else:
            folder.mkdir(parents=True, exist_ok=True)
            if folder.resolve() != folder:
                raise NotADirectoryError(folder)
        # It leaves out itself too, so Git shows nothing of this folder.
        with contextlib.suppress(FileExistsError):
            ignore = os.open(
                ".gitignore" if directory is not None else folder / ".gitignore",
                os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                0o644,
                dir_fd=directory,
            )
            with os.fdopen(ignore, "w") as stream:
                stream.write("*\n")
    except OSError as exc:
        if directory is not None:
            os.close(directory)
        raise web.HTTPConflict(
            text=f"Files cannot be saved in {folder}: {exc.strerror or exc}"
        ) from exc
    return folder, directory


class WebSurface:
    def __init__(
        self, application, auth: BrowserAuth, phase, *, assets: Path = ASSET_DIRECTORY
    ):
        self.application = application
        self.auth = auth
        self.phase = phase
        self.assets = assets.resolve()
        self._uploads = asyncio.Semaphore(4)
        self._upload_lock = asyncio.Lock()

    def build(self) -> dict | None:
        return read_web_build(self.assets)

    def routes(self):
        return [
            web.get("/", self.index),
            web.get("/index.html", self.index),
            web.get("/web-build.json", self.manifest),
            web.get("/assets/{path:.*}", self.asset),
            web.get("/api/session", self.session),
            web.post("/api/uploads", self.upload),
            web.delete("/api/uploads", self.remove_upload),
            web.get("/api/download", self.download),
        ]

    async def index(self, request):
        if self.build() is None or not (self.assets / "index.html").is_file():
            return web.Response(
                status=503,
                text="DeepCode web assets are missing or incompatible. Reinstall a complete release, or run npm ci and npm run build:web in desktop/ before starting this service.",
            )
        return web.FileResponse(self.assets / "index.html")

    async def manifest(self, request):
        build = self.build()
        if build is None:
            raise web.HTTPServiceUnavailable(text="Web assets are unavailable")
        return web.json_response(build)

    async def asset(self, request):
        relative = Path(request.match_info["path"])
        path = (self.assets / "assets" / relative).resolve()
        if (
            relative.is_absolute()
            or ".." in relative.parts
            or not path.is_relative_to(self.assets / "assets")
            or not path.is_file()
        ):
            raise web.HTTPNotFound()
        return web.FileResponse(path)

    async def session(self, request):
        self.auth.require(request)
        return web.json_response(
            {
                "authenticated": True,
                "phase": self.phase(),
                "version": __version__,
                "webBuild": self.build(),
            }
        )

    async def upload(self, request):
        self.auth.require(request)
        if self.phase() != "ready":
            raise web.HTTPServiceUnavailable(text="Service is not accepting uploads")
        if request.content_type != "application/octet-stream":
            raise web.HTTPUnsupportedMediaType(text="Binary upload body required")
        if request.content_length is not None and request.content_length > MAX_UPLOAD:
            raise web.HTTPRequestEntityTooLarge(
                max_size=MAX_UPLOAD, actual_size=request.content_length
            )
        try:
            context = await asyncio.to_thread(
                self.application.workspaces.resolve,
                request.query.get("threadId", ""),
                require_trusted=True,
            )
        except ApplicationError as exc:
            raise web.HTTPForbidden(text=exc.user_message) from exc
        # Only the name counts: a browser-local path is never a path here.
        name = (
            re.sub(r"[^\w.\-]", "_", Path(request.query.get("name", "attachment")).name)
            or "attachment"
        )
        # A file system takes 255 bytes. The ending stays: it tells the kind.
        ending = Path(name).suffix[:20].encode()
        if len(name.encode()) > 200:
            name = (name.encode()[: 200 - len(ending)] + ending).decode(errors="ignore")
        filename = f"deepcode-upload-{secrets.token_hex(12)}-{name}"
        async with self._uploads, self._upload_lock:
            folder, directory = _open_uploads(context.root)
            staging_name = f".{filename}.part"
            target = staging_name if directory is not None else folder / staging_name
            destination = filename if directory is not None else folder / filename
            descriptor = None
            completed = False
            try:
                existing = await asyncio.to_thread(
                    lambda: sum(
                        path.stat().st_size
                        for path in itertools.chain(
                            folder.glob("deepcode-upload-*"),
                            folder.glob(".deepcode-upload-*.part"),
                        )
                        if path.is_file() and not path.is_symlink()
                    )
                )
                no_room = web.HTTPConflict(
                    text=f"Remove files you no longer need from {folder} before adding more (64 MiB in all)"
                )
                if existing >= MAX_UPLOADS:
                    raise no_room
                descriptor = os.open(
                    target,
                    os.O_WRONLY
                    | os.O_CREAT
                    | os.O_EXCL
                    | getattr(os, "O_NOFOLLOW", 0)
                    | getattr(os, "O_BINARY", 0),
                    0o600,
                    dir_fd=directory,
                )
                if os.name == "nt":
                    await _file_io(ensure_private_file, folder / staging_name)
                count = 0
                async for chunk in request.content.iter_chunked(64 * 1024):
                    count += len(chunk)
                    if count > MAX_UPLOAD:
                        raise web.HTTPRequestEntityTooLarge(
                            max_size=MAX_UPLOAD, actual_size=count
                        )
                    if existing + count > MAX_UPLOADS:
                        raise no_room

                    # os.write may be partial even for a regular file.
                    def write_all(data=chunk):
                        view = memoryview(data)
                        while view:
                            written = os.write(descriptor, view)
                            if not written:
                                raise OSError("upload write made no progress")
                            view = view[written:]

                    await _file_io(write_all)
                await _file_io(os.fsync, descriptor)
                os.close(descriptor)
                descriptor = None
                if directory is None:
                    # Windows rename fails if the destination already exists.
                    os.rename(target, destination)
                else:
                    os.link(
                        target,
                        destination,
                        src_dir_fd=directory,
                        dst_dir_fd=directory,
                        follow_symlinks=False,
                    )
                    os.unlink(target, dir_fd=directory)
                    await _file_io(os.fsync, directory)
                completed = True
                return web.json_response(
                    {"path": str(folder / filename), "name": name, "size": count}
                )
            finally:
                if descriptor is not None:
                    os.close(descriptor)
                if not completed:
                    try:
                        os.unlink(target, dir_fd=directory)
                    except FileNotFoundError:
                        pass
                if directory is not None:
                    os.close(directory)

    async def remove_upload(self, request):
        """Delete the copy of a file that was taken off its message again."""
        self.auth.require(request)
        name = Path(request.query.get("path", "")).name
        upload = UPLOAD_NAME.match(name)
        if upload is None:
            raise web.HTTPBadRequest(text="Only an uploaded copy can be removed")

        def remove():
            context = self.application.workspaces.resolve(
                request.query.get("threadId", ""), require_trusted=True
            )
            # Another window may have sent it, and the answer still needs it.
            with self.application.database.read() as connection:
                sent = connection.execute(
                    "SELECT 1 FROM turns WHERE thread_id = :thread"
                    " AND instr(prompt, :upload) UNION ALL"
                    " SELECT 1 FROM items WHERE thread_id = :thread"
                    " AND kind = 'user_message' AND instr(payload_json, :upload)",
                    {"thread": context.thread.id, "upload": upload[0]},
                ).fetchone()
            if sent:
                return
            folder, directory = _open_uploads(context.root)
            try:
                with contextlib.suppress(FileNotFoundError):
                    os.unlink(
                        name if directory is not None else folder / name,
                        dir_fd=directory,
                    )
            finally:
                if directory is not None:
                    os.close(directory)

        try:
            await asyncio.to_thread(remove)
        except ApplicationError as exc:
            raise web.HTTPForbidden(text=exc.user_message) from exc
        return web.json_response({})

    async def download(self, request):
        self.auth.require(request)
        try:
            context = await asyncio.to_thread(
                self.application.workspaces.resolve, request.query.get("threadId", "")
            )
            path = self.application.workspaces.path(
                context, request.query.get("path", "")
            )
        except ApplicationError as exc:
            raise web.HTTPForbidden(text=exc.user_message) from exc
        # Open once; the response uses this descriptor's bytes, not a later path
        # lookup which could follow a swapped symlink.
        async with self._uploads:
            before = path.lstat()
            if not stat.S_ISREG(before.st_mode):
                raise web.HTTPBadRequest(text="Download requires a regular file")
            descriptor = os.open(
                path,
                os.O_RDONLY
                | getattr(os, "O_NOFOLLOW", 0)
                | getattr(os, "O_NONBLOCK", 0)
                | getattr(os, "O_BINARY", 0),
            )
            try:
                info = os.fstat(descriptor)
                if not os.path.samestat(before, info):
                    raise web.HTTPConflict(text="File changed while opening download")
                if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_DOWNLOAD:
                    raise web.HTTPBadRequest(
                        text="Download requires a regular file up to 32 MiB"
                    )
                response = web.StreamResponse(
                    headers={
                        "Content-Type": "application/octet-stream",
                        "Content-Length": str(info.st_size),
                        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(path.name, safe='')}",
                    }
                )
                await response.prepare(request)
                remaining = info.st_size
                while remaining:
                    data = await _file_io(
                        os.read, descriptor, min(64 * 1024, remaining)
                    )
                    if not data:
                        raise ConnectionError("File changed during download")
                    await response.write(data)
                    remaining -= len(data)
                await response.write_eof()
                return response
            finally:
                os.close(descriptor)
