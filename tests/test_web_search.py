"""web_search — the provider-first, HTML-fallback search ladder.

The tool is exercised with fake HTTP clients (and a fake DeepSeek search
poster), so the tests pin the contract without touching the network: the
engine order, the result rendering, the ``max_results`` cap, the API key
handling, and the fallback when one HTML engine is unreachable.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.harness.tools import web_search as web_search_module
from core.harness.tools.web_search import WebSearchTool
from core.network.safe_http import SafeHttpError, SafeHttpResponse

_SEARCH_HTML = """
<html><body>
<div class="result">
  <a rel="nofollow" class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fa">First result</a>
  <a class="result__snippet" href="#">First snippet</a>
</div>
<div class="result">
  <a class="result__a" href="https://example.org/b">Second result</a>
  <a class="result__snippet">Second snippet</a>
</div>
</body></html>
"""

_BING_HTML = """
<html><body><ol id="b_results">
<li class="b_algo"><h2><a href="https://python.org/"><strong>Python</strong>.org</a></h2>
  <div class="b_caption"><p class="b_lineclamp2">The official home of Python.</p></div></li>
<li class="b_algo"><h2><a href="https://example.net/">Second</a></h2>
  <ul><li>nested</li></ul><p>A second snippet.</p></li>
</ol></body></html>
"""


class _FakeClient:
    def __init__(self, body: str, *, status: int = 200):
        self.body = body
        self.status = status
        self.calls: list[dict] = []

    async def get(self, url, **kwargs):
        self.calls.append({"url": url, **kwargs})
        return SafeHttpResponse(
            url=url,
            status=self.status,
            content_type="text/html",
            body=self.body.encode("utf-8"),
        )


class _FallbackClient(_FakeClient):
    """DuckDuckGo is unreachable; Bing answers."""

    async def get(self, url, **kwargs):
        if "duckduckgo" in url:
            raise SafeHttpError("web request failed")
        return await super().get(url, **kwargs)


@pytest.mark.asyncio
async def test_web_search_parses_results_and_unwraps_redirects():
    client = _FakeClient(_SEARCH_HTML)
    out = await WebSearchTool(client=client, api_key="").execute(query="example")
    assert "1. First result" in out
    assert "https://example.com/a" in out
    assert "2. Second result" in out and "https://example.org/b" in out
    assert "First snippet" in out
    assert client.calls[0]["params"] == {"q": "example", "kl": "wt-wt"}


@pytest.mark.asyncio
async def test_web_search_limits_and_empty_results():
    out = await WebSearchTool(client=_FakeClient(_SEARCH_HTML), api_key="").execute(
        query="example", max_results=1
    )
    assert "First result" in out and "Second result" not in out

    failed = await WebSearchTool(
        client=_FakeClient("<html>no results</html>"), api_key=""
    ).execute(query="example")
    assert failed.is_error and "no results" in failed


@pytest.mark.asyncio
async def test_web_search_falls_back_to_bing(monkeypatch):
    monkeypatch.delenv("DEEPCODE_WEB_SEARCH_URL", raising=False)
    client = _FallbackClient(_BING_HTML)
    out = await WebSearchTool(client=client, api_key="").execute(query="python")
    assert "1. Python.org" in out
    assert "https://python.org/" in out
    assert "The official home of Python." in out
    assert "2. Second" in out and "A second snippet." in out
    assert any("bing.com" in call["url"] for call in client.calls)


@pytest.mark.asyncio
async def test_web_search_requires_a_query():
    out = await WebSearchTool(client=_FakeClient(_SEARCH_HTML), api_key="").execute(
        query="  "
    )
    assert "query is required" in out


class _FakePoster:
    def __init__(self, payload: dict | None = None, *, error: Exception | None = None):
        self.payload = payload or {"results": []}
        self.error = error
        self.calls: list[dict] = []

    async def post_json(self, url, *, headers, body):
        self.calls.append({"url": url, "headers": headers, "body": body})
        if self.error is not None:
            raise self.error
        return self.payload


@pytest.mark.asyncio
async def test_web_search_prefers_the_deepseek_search_api():
    poster = _FakePoster(
        {
            "results": [
                {
                    "title": "DeepSeek result",
                    "url": "https://api.example.com/page",
                    "snippet": "From the\nAPI.",
                }
            ]
        }
    )
    client = _FakeClient(_SEARCH_HTML)
    tool = WebSearchTool(client=client, search_api=poster, api_key="test-key")
    out = await tool.execute(query="x" * 200, max_results=3)
    assert "1. DeepSeek result" in out and "https://api.example.com/page" in out
    assert "From the API." in out
    assert client.calls == []
    call = poster.calls[0]
    assert call["url"] == "https://api.deepseek.com/v1/tools/search"
    assert call["headers"]["Authorization"] == "Bearer test-key"
    assert len(call["body"]["query"]) == 128
    assert call["body"]["count"] == 3
    # The key must never appear in the rendered tool output.
    assert "test-key" not in out


@pytest.mark.asyncio
async def test_web_search_falls_back_when_the_search_api_fails(monkeypatch):
    monkeypatch.delenv("DEEPCODE_WEB_SEARCH_URL", raising=False)
    poster = _FakePoster(error=SafeHttpError("search API returned HTTP 503"))
    client = _FakeClient(_SEARCH_HTML)
    tool = WebSearchTool(client=client, search_api=poster, api_key="test-key")
    out = await tool.execute(query="example")
    assert "1. First result" in out
    assert poster.calls and client.calls


_EXA_TEXT = """Title: Free threading
URL: https://docs.example.org/free-threading
Published: 2026-12-31T00:00:00.000Z
Author: N/A
Highlights:
# How to
Run threads
in parallel.

---

Title: Second page
URL: https://example.net/two
Published: N/A
Author: N/A
Highlights:
More.
"""


@pytest.mark.asyncio
async def test_web_search_uses_the_keyless_api_without_a_key(monkeypatch):
    monkeypatch.delenv("DEEPCODE_WEB_SEARCH_URL", raising=False)
    monkeypatch.setenv("DEEPCODE_WEB_SEARCH_API_KEY", "")
    result = {"content": [{"type": "text", "text": _EXA_TEXT}]}
    poster = _FakePoster({"jsonrpc": "2.0", "id": 1, "result": result})
    client = _FakeClient(_SEARCH_HTML)
    tool = WebSearchTool(client=client, search_api=poster)

    out = await tool.execute(query="free threading", max_results=2)

    assert "1. Free threading\n   https://docs.example.org/free-threading" in out
    assert "   # How to Run threads in parallel.\n2. " in out
    assert "2. Second page\n   https://example.net/two" in out
    assert client.calls == []
    assert "Authorization" not in poster.calls[0]["headers"]

    # Past its free rate limit it answers with a notice, not with results.
    result["isError"] = True
    assert "1. First result" in await tool.execute(query="example")


@pytest.mark.asyncio
async def test_json_poster_reads_an_mcp_event():
    async def reply(_request: web.Request) -> web.Response:
        return web.Response(text='event: message\ndata: {"result": {"n": 1}}\n\n')

    app = web.Application()
    app.router.add_post("/", reply)
    async with TestServer(app) as server:
        poster = web_search_module._AiohttpJsonPoster()  # noqa: SLF001
        answer = await poster.post_json(str(server.make_url("/")), headers={}, body={})
    assert answer == {"result": {"n": 1}}


@pytest.mark.parametrize(
    ("query", "title", "kept"),
    [
        ("Rust async trait 教程", "Orangutan tool use, a trait", False),
        ("python 3.14 free threading", "Google Translate, free of charge", False),
        ("python 3.14 free threading", "Python support for free threading", True),
        ("今天北京天气", "北京天气预报", True),
        ("今天北京天气", "Lost in Iceland", False),
        ("2026年高考时间安排", "2026 - Wikipedia", False),
        ("量子计算最近有什么进展", "量子计算研究进展", True),
        ("Привет", "Hello", True),  # no words it can compare: keep the row
    ],
)
def test_an_unrelated_bing_page_is_dropped(query, title, kept):
    row = {"title": title, "url": "https://example.com/", "snippet": ""}
    assert web_search_module._on_topic([row], query) == [row] * kept  # noqa: SLF001


@pytest.mark.asyncio
async def test_web_search_skips_the_search_api_without_a_key():
    poster = _FakePoster({"results": [{"title": "no", "url": "https://example.com"}]})
    client = _FakeClient(_SEARCH_HTML)
    tool = WebSearchTool(client=client, search_api=poster, api_key="")
    out = await tool.execute(query="example")
    assert "First result" in out
    assert poster.calls == []


def test_search_api_key_resolution_honours_the_explicit_override(monkeypatch):
    monkeypatch.setenv("DEEPCODE_WEB_SEARCH_API_KEY", "  explicit-key  ")
    assert web_search_module.resolve_search_api_key() == "explicit-key"
    # An explicitly empty override disables the engine; it does not fall
    # through to whatever the provider connection is configured with.
    monkeypatch.setenv("DEEPCODE_WEB_SEARCH_API_KEY", "")
    assert web_search_module.resolve_search_api_key() is None


@pytest.mark.parametrize(
    ("base", "expected"),
    [
        ("https://api.deepseek.com/v1", "demo"),
        ("https://search.example.invalid/v1", None),
        ("https://api.deepseek.com:8443", None),
    ],
)
def test_model_credential_stays_on_its_configured_origin(monkeypatch, base, expected):
    from types import SimpleNamespace
    from core.providers.profiles import ConnectionResolver

    monkeypatch.delenv("DEEPCODE_WEB_SEARCH_API_KEY", raising=False)
    monkeypatch.setattr("core.config.load_config", lambda: None)
    monkeypatch.setattr(ConnectionResolver, "__init__", lambda self, config: None)
    monkeypatch.setattr(
        ConnectionResolver,
        "resolve_connection",
        lambda self, name: SimpleNamespace(api_key="demo", api_base=base),
    )
    assert web_search_module.resolve_search_api_key() == expected
