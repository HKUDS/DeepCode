"""A slow service is reported once, as slow — never retried as a lost link."""

from __future__ import annotations

import asyncio
import time

import pytest

import app_server.protocol.timeouts as timeouts
from app_server.blocking_client import BlockingServiceClient, RemoteApplicationError
from tests.app_server.support import control_server
from tests.app_server.test_native_client import publish


def test_slow_read_is_asked_once_and_keeps_the_connection(tmp_path, monkeypatch):
    monkeypatch.setattr(timeouts, "DEFAULT_TIMEOUT", 0.2)

    async def scenario():
        async with control_server(tmp_path) as (control, _):
            files, lease = publish(control)
            calls = []
            original = control.host.application.threads.list

            def slow(*args, **kwargs):
                calls.append(1)
                time.sleep(0.6)
                return original(*args, **kwargs)

            monkeypatch.setattr(control.host.application.threads, "list", slow)
            client = await asyncio.to_thread(BlockingServiceClient, files)
            try:
                started = time.monotonic()
                with pytest.raises(RemoteApplicationError) as raised:
                    await asyncio.to_thread(client.call, "thread/list", {"limit": 5})
                elapsed = time.monotonic() - started
                assert raised.value.timed_out is True
                assert "did not answer within 0.2s" in str(raised.value)
                assert calls == [1]
                # The socket was fine; nothing reconnected.
                assert client.generation == 0
                assert elapsed < 1.0
            finally:
                await asyncio.to_thread(client.close)
                files.clear()
                lease.close()

    asyncio.run(scenario())


def test_requests_that_wait_on_a_model_or_process_get_their_own_budget():
    assert timeouts.request_timeout("thread/list") == 25.0
    assert timeouts.request_timeout("provider/test") == 120.0
    assert timeouts.request_timeout("thread/context/compact") == 600.0
    # An MCP server may be configured to take up to 300s to start.
    assert timeouts.request_timeout("mcp/probe") > 300.0
    # So may dictation (600s), and a test run asks for up to 1800s.
    assert timeouts.request_timeout("dictation/transcribe") > 600.0
    assert timeouts.request_timeout("test/run") > 1800.0
    # Each of these runs several Git commands with a limit of 30s or more.
    for method in ("git/status", "git/diff", "git/discard", "git/worktree/create"):
        assert timeouts.request_timeout(method) > 60.0
    # Git may take up to 300s to delete a Session's worktree.
    for method in ("git/worktree/remove", "thread/delete"):
        assert timeouts.request_timeout(method) > 300.0
