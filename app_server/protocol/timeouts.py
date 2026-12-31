"""How long a client waits for each method's answer.

The service sends these in ``initialize`` so the Desktop host and the browser
wait as long as the native client does, instead of keeping their own copies.
"""

from __future__ import annotations

# Requests that wait on a model or an external process (a provider probe, a
# /compact summary, an MCP server start that may take up to its configured
# 300s) legitimately outlast the default budget; the server keeps working on
# them either way, so timing out early only hides a result that is coming.
SLOW_METHOD_TIMEOUTS = {
    "provider/test": 120.0,
    # A provider that does not answer takes its whole network timeout.
    "model/list": 30.0,
    "provider/discover": 30.0,
    "thread/context/compact": 600.0,
    # The files of the folder are looked through, the first time all of them.
    "thread/rewind/preview": 120.0,
    "thread/rewind": 120.0,
    "thread/rewind/undo": 120.0,
    "mcp/probe": 330.0,
    # Git downloads: a catalog, or one plugin to look at.
    "plugins/catalog": 330.0,
    "plugins/preview": 330.0,
    # The configured limit goes up to 600s, a test run's up to 1800s.
    "dictation/transcribe": 630.0,
    "test/run": 1830.0,
    # Waits up to 20s for a server that may not answer.
    "mcp/oauth/start": 30.0,
    # Several Git commands, each allowed 30s (60s to make a worktree, which then
    # gets what is not committed yet, and 300s to delete one).
    "git/status": 90.0,
    "git/diff": 330.0,
    "git/discard": 330.0,
    "git/worktree/create": 330.0,
    "git/worktree/remove": 330.0,
    # Takes the Session's worktree along.
    "thread/delete": 330.0,
}
DEFAULT_TIMEOUT = 25.0


def request_timeout(method: str) -> float:
    return SLOW_METHOD_TIMEOUTS.get(method, DEFAULT_TIMEOUT)


def timeout_capabilities() -> dict:
    return {
        "defaultSeconds": DEFAULT_TIMEOUT,
        "methodSeconds": dict(SLOW_METHOD_TIMEOUTS),
    }
