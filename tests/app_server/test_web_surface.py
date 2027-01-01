from __future__ import annotations

import asyncio
import json
import os
import subprocess
from pathlib import Path

import pytest

from core.domain import TrustState, Turn
from core.persistence.execution_repository import TurnRepository
from core.version import __version__
from tests.app_server.support import auth, body, control_server


async def browser_headers(control, client):
    ticket = (
        await (
            await client.post(
                "/control/rpc", headers=auth(control), json=body("auth/issue")
            )
        ).json()
    )["result"]["ticket"]
    response = await client.post(
        "/auth/exchange",
        headers={"Origin": control.record.url},
        json={"ticket": ticket},
    )
    session = (await response.json())["session"]
    return {"Origin": control.record.url, "Authorization": f"Bearer {session}"}


def test_static_assets_missing_build_and_path_boundaries(tmp_path):
    async def scenario():
        async with control_server(tmp_path) as (control, client):
            assets = tmp_path / "assets-root"
            assets.mkdir()
            control.web_surface.assets = assets
            response = await client.get("/")
            assert response.status == 503
            assert "build:web" in await response.text()
            (assets / "assets").mkdir()
            (assets / "index.html").write_text('<script src="/assets/app.js"></script>')
            (assets / "assets" / "app.js").write_text("console.log('app')")
            (assets / "web-build.json").write_text(
                json.dumps({"version": __version__, "buildId": "test-build"})
            )
            response = await client.get("/")
            assert response.status == 200
            assert (
                "frame-ancestors 'self'" in response.headers["Content-Security-Policy"]
            )
            assert response.headers["Cache-Control"] == "no-store"
            assert (await client.get("/assets/app.js")).status == 200
            outside = tmp_path / "secret.txt"
            outside.write_text("private")
            (assets / "assets" / "escape.js").symlink_to(outside)
            assert (await client.get("/assets/escape.js")).status == 404
            assert (await client.get("/api/session")).status == 401
            headers = await browser_headers(control, client)
            assert (await client.get("/api/session", headers=headers)).status == 200
            assert (
                await client.get(
                    "/api/session",
                    headers={**headers, "Origin": "https://evil.invalid"},
                )
            ).status == 403

    asyncio.run(scenario())


@pytest.mark.skipif(os.name == "nt", reason="POSIX descriptor containment test")
def test_upload_download_trust_size_origin_and_symlinks(tmp_path):
    async def scenario():
        async with control_server(tmp_path) as (control, client):
            app = control.host.application
            workspace = tmp_path / "workspace"
            workspace.mkdir()
            project = app.projects.add(str(workspace), trust_state=TrustState.TRUSTED)
            thread = app.threads.start(project.id, title="Browser files")
            headers = {
                **await browser_headers(control, client),
                "Content-Type": "application/octet-stream",
            }
            payload = "Browser attachment 汉🙂\n".encode() * 2000
            url = f"/api/uploads?threadId={thread.id}&name=../context.txt"
            assert (await client.post(url, data=b"denied")).status == 403
            assert (
                await client.post(
                    url,
                    headers={**headers, "Origin": "https://evil.invalid"},
                    data=b"denied",
                )
            ).status == 403
            response = await client.post(url, headers=headers, data=payload)
            assert response.status == 200
            uploaded = await response.json()
            path = Path(uploaded["path"])
            uploads = workspace / ".deepcode" / "uploads"
            assert path.parent == uploads and path.name.startswith("deepcode-upload-")
            assert path.read_bytes() == payload
            relative = path.relative_to(workspace).as_posix()
            response = await client.get(
                f"/api/download?threadId={thread.id}&path={relative}", headers=headers
            )
            assert response.status == 200 and await response.read() == payload
            assert response.headers["Content-Type"] == "application/octet-stream"
            assert response.headers["Content-Disposition"].startswith("attachment;")
            # A long name loses its middle, never the ending that tells its kind.
            for name in ("a" * 300 + ".pdf", "论文" * 80 + ".md"):
                response = await client.post(
                    "/api/uploads",
                    params={"threadId": thread.id, "name": name},
                    headers=headers,
                    data=b"long",
                )
                assert response.status == 200, name
                long = Path((await response.json())["path"])
                assert long.suffix == Path(name).suffix and long.read_bytes() == b"long"
                assert len(long.name.encode()) <= 245
            before = set(uploads.iterdir())
            app.projects.update(project.id, trust_state=TrustState.UNTRUSTED)
            assert (
                await client.post(url, headers=headers, data=b"not trusted")
            ).status == 403
            app.projects.update(project.id, trust_state=TrustState.TRUSTED)
            response = await client.post(
                url, headers=headers, data=b"x" * (10 * 1024 * 1024 + 1)
            )
            assert response.status == 413 and set(uploads.iterdir()) == before
            # Full before this one is in: said as such, and nothing half done stays.
            old = uploads / "deepcode-upload-old"
            with old.open("wb") as handle:
                handle.truncate(64 * 1024 * 1024 - 100)
            response = await client.post(url, headers=headers, data=b"x" * 101)
            assert response.status == 409 and "64 MiB in all" in await response.text()
            old.unlink()
            assert set(uploads.iterdir()) == before
            outside = tmp_path / "outside.txt"
            outside.write_text("private")
            (workspace / "escape.txt").symlink_to(outside)
            assert (
                await client.get(
                    f"/api/download?threadId={thread.id}&path=escape.txt",
                    headers=headers,
                )
            ).status == 403
            os.mkfifo(workspace / "fifo")
            assert (
                await client.get(
                    f"/api/download?threadId={thread.id}&path=fifo", headers=headers
                )
            ).status == 400
            control.phase = "drained"
            assert (
                await client.post(url, headers=headers, data=b"paused")
            ).status == 503
            assert (
                await client.get(
                    f"/api/download?threadId={thread.id}&path={relative}",
                    headers=headers,
                )
            ).status == 200

    asyncio.run(asyncio.wait_for(scenario(), 20))


@pytest.mark.parametrize("cancel", [False, True])
def test_upload_is_published_only_when_complete_and_cleans_up_on_cancel(
    tmp_path, cancel
):
    async def scenario():
        async with control_server(tmp_path) as (control, client):
            app = control.host.application
            workspace = tmp_path / "workspace"
            uploads = workspace / ".deepcode" / "uploads"
            workspace.mkdir()
            project = app.projects.add(str(workspace), trust_state=TrustState.TRUSTED)
            thread = app.threads.start(project.id, title="Atomic upload")
            headers = {
                **await browser_headers(control, client),
                "Content-Type": "application/octet-stream",
            }
            release = asyncio.Event()

            async def chunks():
                yield b"first"
                await release.wait()
                yield b"second"

            pending = asyncio.ensure_future(
                client.post(
                    f"/api/uploads?threadId={thread.id}&name=sample.txt",
                    headers=headers,
                    data=chunks(),
                )
            )
            async with asyncio.timeout(5):
                while not list(uploads.glob(".deepcode-upload-*.part")):
                    await asyncio.sleep(0.01)
            assert list(uploads.glob("deepcode-upload-*")) == []
            if cancel:
                pending.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await pending
                release.set()
                async with asyncio.timeout(5):
                    while list(uploads.glob(".deepcode-upload-*.part")):
                        await asyncio.sleep(0.01)
                assert [path.name for path in uploads.iterdir()] == [".gitignore"]
            else:
                release.set()
                response = await pending
                assert response.status == 200
                path = Path((await response.json())["path"])
                assert path.read_bytes() == b"firstsecond"
                assert list(uploads.glob(".deepcode-upload-*.part")) == []

    asyncio.run(asyncio.wait_for(scenario(), 15))


@pytest.mark.skipif(os.name == "nt", reason="POSIX link and descriptor test")
def test_an_upload_stays_out_of_git_and_goes_unless_a_message_carries_it(tmp_path):
    async def scenario():
        async with control_server(tmp_path) as (control, client):
            app = control.host.application
            workspace = tmp_path / "workspace"
            workspace.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=workspace, check=True)
            project = app.projects.add(str(workspace), trust_state=TrustState.TRUSTED)
            thread = app.threads.start(project.id, title="Attachments")
            headers = {
                **await browser_headers(control, client),
                "Content-Type": "application/octet-stream",
            }

            async def upload():
                url = f"/api/uploads?threadId={thread.id}&name=论文.md"
                return await client.post(url, headers=headers, data=b"text")

            async def remove(path):
                query = {"threadId": thread.id, "path": str(path)}
                response = await client.delete(
                    "/api/uploads", params=query, headers=headers
                )
                return response.status

            taken_off = Path((await (await upload()).json())["path"])
            sent = Path((await (await upload()).json())["path"])
            status = subprocess.run(
                ["git", "status", "--porcelain", "-uall"],
                cwd=workspace,
                capture_output=True,
                check=True,
            )
            assert status.stdout == b""

            with app.database.transaction() as connection:
                TurnRepository(connection).add(
                    Turn(thread_id=thread.id, ordinal=1, prompt=f"Read {sent.name}")
                )
            own = workspace / "app.py"
            own.write_text("print()")
            assert await remove(taken_off) == 200 and not taken_off.exists()
            assert await remove(taken_off) == 200
            assert await remove(sent) == 200 and sent.exists()
            assert await remove(own) == 400 and own.exists()

            outside = tmp_path / "outside"
            outside.mkdir()
            (workspace / ".deepcode").rename(tmp_path / "moved")
            (workspace / ".deepcode").symlink_to(outside)
            assert (await upload()).status == 409 and list(outside.iterdir()) == []

    asyncio.run(asyncio.wait_for(scenario(), 20))
