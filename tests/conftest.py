"""Test-wide isolation for DeepCode's process-global SessionStore."""

from __future__ import annotations

import pytest


# The longest a test's id may be. Ids are printed by ``pytest -v``, which is
# how CI runs the tests.
MAX_TEST_ID_CHARS = 1_000


def pytest_collection_modifyitems(items):
    """Refuse a test whose id is too long to print.

    A parametrised test takes its id from its values unless it is given one.
    A value of a million characters once made a single log line of two
    million: the CI runner never got past it, the job ran into its time
    limit with every test passing, and no log was kept. Such a test is named
    here instead, before anything runs.
    """
    too_long = [item.nodeid for item in items if len(item.nodeid) > MAX_TEST_ID_CHARS]
    if too_long:
        shown = "\n".join(
            f"  {nodeid[:160]}… ({len(nodeid):,} characters)"
            for nodeid in too_long[:10]
        )
        raise pytest.UsageError(
            f"These test ids are longer than {MAX_TEST_ID_CHARS:,} characters, "
            "which the CI log cannot take. Give the parameters short names with "
            f"`ids=` or `pytest.param(..., id=...)`:\n{shown}"
        )


@pytest.fixture(autouse=True)
def _isolate_session_store(tmp_path, monkeypatch):
    home = tmp_path / "deepcode-home"
    monkeypatch.setenv("DEEPCODE_HOME", str(home))
    monkeypatch.setenv("DEEPCODE_SESSIONS_DIR", str(home / "sessions"))
    from core.providers.registry import PROVIDERS

    credential_environment_names = {
        "ANTHROPIC_API_KEY",
        "AZURE_OPENAI_API_KEY",
        "DEEPSEEK_API_KEY",
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "GROQ_API_KEY",
        "OPENAI_API_KEY",
        "OPENROUTER_API_KEY",
        *(provider.env_key for provider in PROVIDERS if provider.env_key),
    }
    for name in credential_environment_names:
        monkeypatch.delenv(name, raising=False)
    # A developer's own command policy would decide commands in tests.
    monkeypatch.delenv("DEEPCODE_EXEC_POLICY", raising=False)
    # And their prompt cue would add a section to every built system prompt.
    monkeypatch.delenv("DEEPCODE_PROMPT_CUE", raising=False)
    # Nor does a test take the developer's own proxy to the network.
    monkeypatch.setattr("core.network.safe_http.getproxies", dict)
    import core.compat.runtime as runtime_module
    import core.sessions.store as store_module

    monkeypatch.setattr(store_module, "_DEFAULT_STORE", None)
    monkeypatch.setattr(runtime_module, "_runtime", None)
    yield


@pytest.fixture
def plain_shell(monkeypatch):
    """Open terminals in /bin/sh rather than the developer's login shell.

    An interactive login shell runs its rc files first (a conda hook alone
    takes seconds, far longer on a loaded machine), which used up the few
    seconds PTY tests allow for output from the command they type into it.
    """
    monkeypatch.setenv("SHELL", "/bin/sh")


@pytest.fixture
def shared_cli_service(monkeypatch):
    """Real HTTP/WS host in a test thread, so patched model providers stay local."""
    import asyncio
    import threading
    from core.application.agent_adapter import ConfiguredAgentSessionFactory
    from core.harness.permissions import PermissionMode
    from tests.app_server.support import control_server
    from tests.app_server.test_native_client import publish

    loop = asyncio.new_event_loop()
    thread = threading.Thread(target=loop.run_forever, daemon=True)
    thread.start()
    contexts = []
    lock = threading.Lock()

    async def open_host(files):
        context = control_server(
            files.database.parent,
            database_name=files.database.name,
            session_factory=ConfiguredAgentSessionFactory(
                default_permission_mode=PermissionMode.DEFAULT, streaming=False
            ),
        )
        control, _ = await context.__aenter__()
        published, lease = publish(control)
        contexts.append((context, published, lease))
        return await control.status()

    def start(files, **_kwargs):
        with lock:
            if not files.running():
                return asyncio.run_coroutine_threadsafe(open_host(files), loop).result(
                    20
                )

    monkeypatch.setattr("cli.service_cli.start_service", start)
    yield

    async def cleanup():
        for context, files, lease in reversed(contexts):
            try:
                await context.__aexit__(None, None, None)
            finally:
                files.clear()
                lease.close()

    try:
        asyncio.run_coroutine_threadsafe(cleanup(), loop).result(30)
    finally:
        loop.call_soon_threadsafe(loop.stop)
        thread.join(5)
        loop.close()
