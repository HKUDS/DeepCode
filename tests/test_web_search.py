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


@pytest.mark.asyncio
async def test_context_search_uses_highlights_and_fixed_contract(monkeypatch):
    monkeypatch.delenv("DEEPCODE_WEB_SEARCH_URL", raising=False)
    monkeypatch.setenv("CONTEXT_DEV_API_KEY", " synthetic-context-key ")
    poster = _FakePoster(
        {
            "results": [
                {
                    "title": "Context result",
                    "url": "https://example.com/source",
                    "description": "description",
                    "highlights": ["Relevant passage", "Second passage"],
                }
            ]
        }
    )
    client = _FakeClient(_SEARCH_HTML)
    out = await WebSearchTool(client=client, search_api=poster, api_key="").execute(
        query="example", max_results=2
    )
    assert "Relevant passage Second passage" in out and "description" not in out
    assert "synthetic-context-key" not in out
    assert client.calls == []
    assert poster.calls == [
        {
            "url": "https://api.context.dev/v1/search",
            "headers": {
                "Authorization": "Bearer synthetic-context-key",
                "Accept": "application/json",
            },
            "body": {
                "query": "example",
                "index": {"id": "web", "highlights": {}},
                "limit": 2,
            },
        }
    ]


@pytest.mark.asyncio
async def test_context_preserves_deepseek_priority(monkeypatch):
    monkeypatch.delenv("DEEPCODE_WEB_SEARCH_URL", raising=False)
    monkeypatch.setenv("CONTEXT_DEV_API_KEY", "synthetic-context-key")
    poster = _FakePoster(
        {
            "results": [
                {"title": "DeepSeek", "url": "https://example.com", "snippet": "first"}
            ]
        }
    )
    out = await WebSearchTool(
        client=_FakeClient(_SEARCH_HTML), search_api=poster, api_key="deepseek-key"
    ).execute(query="example")
    assert "DeepSeek" in out
    assert len(poster.calls) == 1 and "deepseek.com" in poster.calls[0]["url"]


@pytest.mark.asyncio
async def test_context_respects_custom_html_endpoint(monkeypatch):
    monkeypatch.setenv("DEEPCODE_WEB_SEARCH_URL", "https://search.example.com")
    monkeypatch.setenv("CONTEXT_DEV_API_KEY", "synthetic-context-key")
    poster = _FakePoster()
    out = await WebSearchTool(
        client=_FakeClient(_SEARCH_HTML), search_api=poster, api_key=""
    ).execute(query="example")
    assert "First result" in out and not poster.calls


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload",
    [
        {"results": None},
        {"results": [None]},
        {"results": [{"url": 3}]},
        {
            "results": [
                {"title": "bad", "url": "https://example.com", "highlights": [3]}
            ]
        },
        {"results": []},
    ],
)
async def test_context_invalid_or_empty_results_use_existing_fallback(
    monkeypatch, payload
):
    monkeypatch.delenv("DEEPCODE_WEB_SEARCH_URL", raising=False)
    monkeypatch.setenv("CONTEXT_DEV_API_KEY", "synthetic-context-key")
    poster = _FakePoster(payload)
    out = await WebSearchTool(
        client=_FakeClient(_SEARCH_HTML), search_api=poster, api_key=""
    ).execute(query="example")
    assert "First result" in out
    assert len(poster.calls) == 1 and "context.dev" in poster.calls[0]["url"]


@pytest.mark.asyncio
async def test_context_diagnostics_cannot_echo_key(monkeypatch):
    monkeypatch.delenv("DEEPCODE_WEB_SEARCH_URL", raising=False)
    key = "synthetic-'\\\n-key"
    monkeypatch.setenv("CONTEXT_DEV_API_KEY", key)
    poster = _FakePoster(error=SafeHttpError(repr(key)))
    out = await WebSearchTool(
        client=_FakeClient(""), search_api=poster, api_key=""
    ).execute(query="example")
    assert out.is_error and "Context: request failed" in out
    assert key not in out and repr(key) not in out


@pytest.mark.asyncio
async def test_context_description_and_result_limit(monkeypatch):
    monkeypatch.delenv("DEEPCODE_WEB_SEARCH_URL", raising=False)
    monkeypatch.setenv("CONTEXT_DEV_API_KEY", "synthetic-context-key")
    poster = _FakePoster(
        {
            "results": [
                {
                    "title": "description-only",
                    "url": "https://example.com",
                    "description": "Search description",
                },
                {"title": "must be capped", "url": "https://example.org"},
            ]
        }
    )
    out = await WebSearchTool(
        client=_FakeClient(""), search_api=poster, api_key=""
    ).execute(query="example", max_results=1)
    assert "Search description" in out and "must be capped" not in out
