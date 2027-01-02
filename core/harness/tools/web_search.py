"""web_search — a web search tool with a provider-first, HTML fallback ladder.

Claude-Code-style agents can look things up without first guessing a URL.
When a DeepSeek credential is configured the tool asks the DeepSeek Search
API first (structured JSON results); otherwise, or when that call fails, it
asks Exa's public MCP server, which needs no key, and then a public HTML search
page. It returns titles, links, and snippets. The HTML engines reuse :class:`core.network.safe_http.SafeHttpClient`, so the same
SSRF, redirect, size, and content-type protections as ``web_fetch`` apply.

Engines are tried in order: DeepSeek Search (only when a key resolves), Exa,
DuckDuckGo's HTML endpoint, then Bing's. A network that reaches one but not
the other still searches (DuckDuckGo's endpoint is unreachable from some
networks where Bing answers). Setting ``DEEPCODE_WEB_SEARCH_URL`` to a
self-hosted page with DuckDuckGo's result markup replaces the engine list.

Search engines rate-limit and CAPTCHA aggressively; failures are returned as
tool data with a fallback hint rather than raised. The DeepSeek key is never
logged or included in errors.
"""

from __future__ import annotations

import asyncio
import json
import base64
import os
import re
from html.parser import HTMLParser
from typing import Any, Protocol
from urllib.parse import parse_qs, unquote, urlsplit

import aiohttp

from core.agent_runtime.tools.base import Tool, ToolResult, tool_parameters
from core.network.safe_http import (
    SafeHttpClient,
    SafeHttpError,
    SafeHttpResponse,
    SafeHttpPolicy,
    read_limited_body,
    user_proxy,
)

_DUCKDUCKGO = "https://html.duckduckgo.com/html/"
_BING = "https://www.bing.com/search"
_DEEPSEEK_SEARCH = "https://api.deepseek.com/v1/tools/search"
_EXA_SEARCH = "https://mcp.exa.ai/mcp"
_DEEPSEEK_QUERY_CHARS = 128
_DEEPSEEK_TIMEOUT_SECONDS = 15.0
_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
_EXA_RESULT = re.compile(r"Title: (?P<title>.*)\nURL: (?P<url>\S+)(?P<rest>[\s\S]*)")
_MAX_RESULTS = 10
_MAX_QUERY_CHARS = 400
_SNIPPET_CHARS = 320


class _HttpClient(Protocol):
    async def get(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        accepted_content_types: tuple[str, ...] | None = None,
    ) -> SafeHttpResponse: ...


class _JsonPoster(Protocol):
    async def post_json(
        self, url: str, *, headers: dict[str, str], body: dict[str, Any]
    ) -> dict[str, Any]: ...


class _AiohttpJsonPoster:
    """POST JSON to the fixed, trusted search-API endpoints.

    ``SafeHttpClient`` is deliberately GET-only, so the API engines carry their
    own tiny transport. The URL is a module constant (never user input),
    redirects are not followed, and every failure is reported without request
    headers so the bearer key cannot leak into tool output.
    """

    def __init__(self, *, timeout_seconds: float = _DEEPSEEK_TIMEOUT_SECONDS) -> None:
        self._timeout = timeout_seconds

    async def post_json(
        self, url: str, *, headers: dict[str, str], body: dict[str, Any]
    ) -> dict[str, Any]:
        timeout = aiohttp.ClientTimeout(total=self._timeout, connect=10.0)
        try:
            async with aiohttp.ClientSession(
                timeout=timeout,
                cookie_jar=aiohttp.DummyCookieJar(),
                trust_env=False,
            ) as session:
                async with session.post(
                    url,
                    json=body,
                    headers=headers,
                    allow_redirects=False,
                    proxy=await asyncio.to_thread(user_proxy, url),
                ) as response:
                    if not 200 <= response.status < 300:
                        raise SafeHttpError(
                            f"search API returned HTTP {response.status}"
                        )
                    body_bytes = await read_limited_body(
                        response, SafeHttpPolicy().max_response_bytes
                    )
                    text = body_bytes.decode("utf-8")
                    if text.startswith("event:"):  # an MCP server's one event
                        text = text.partition("\ndata:")[2]
                    data = json.loads(text)
        except SafeHttpError:
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError) as exc:
            raise SafeHttpError("search API request failed") from exc
        if not isinstance(data, dict):
            raise SafeHttpError("search API returned an unexpected payload")
        return data


def resolve_search_api_key() -> str | None:
    """The DeepSeek key for the Search API, or ``None`` when unconfigured.

    An explicit ``DEEPCODE_WEB_SEARCH_API_KEY`` wins (lets a user route search
    through a different account or disable the engine by setting it empty),
    then the configured ``deepseek`` connection — the same env → ``.env`` →
    keyring → credential-store → legacy-config chain the provider uses.
    Config problems degrade to the HTML engines instead of failing the tool.
    """

    explicit = os.environ.get("DEEPCODE_WEB_SEARCH_API_KEY")
    if explicit is not None:
        return explicit.strip() or None
    try:
        from core.config import load_config
        from core.providers.profiles import ConnectionResolver

        connection = ConnectionResolver(load_config()).resolve_connection("deepseek")
    except Exception:  # noqa: BLE001 - search must never crash on config
        return None
    # A connection named deepseek can point at a privately configured gateway.
    # Its credential belongs to that origin; the search API has a fixed origin.
    try:
        base = urlsplit(connection.api_base or "")
        if (
            base.scheme != "https"
            or base.hostname != urlsplit(_DEEPSEEK_SEARCH).hostname
            or base.port not in (443, None)
            or base.username is not None
        ):
            return None
    except ValueError:
        return None
    key = connection.api_key
    return key.strip() if isinstance(key, str) and key.strip() else None


class _ResultParser(HTMLParser):
    """Collect DuckDuckGo ``result__a`` links and ``result__snippet`` text."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.results: list[dict[str, str]] = []
        self._current: dict[str, str] | None = None
        self._capture: str | None = None
        self._buffer: list[str] = []

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag.lower() != "a":
            return
        attributes = {name.lower(): value or "" for name, value in attrs}
        classes = attributes.get("class", "").split()
        if "result__a" in classes:
            self._finish()
            self._current = {
                "title": "",
                "url": attributes.get("href", ""),
                "snippet": "",
            }
            self._capture = "title"
            self._buffer = []
        elif "result__snippet" in classes and self._current is not None:
            self._capture = "snippet"
            self._buffer = []

    def handle_data(self, data: str) -> None:
        if self._capture is not None:
            self._buffer.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() != "a" or self._capture is None:
            return
        text = " ".join("".join(self._buffer).split())
        if self._current is not None:
            self._current[self._capture] = text
        self._capture = None
        self._buffer = []

    def close(self) -> None:
        super().close()
        self._finish()

    def _finish(self) -> None:
        if self._current is not None and self._current.get("url"):
            self.results.append(self._current)
        self._current = None


class _BingParser(HTMLParser):
    """Collect Bing's organic ``li.b_algo`` blocks.

    Each block has its title in ``h2 > a`` and usually its snippet in the first
    ``p`` below. Bing nests other lists inside the block, so a depth counter
    (not the first ``</li>``) decides when a result ends.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.results: list[dict[str, str]] = []
        self._current: dict[str, str] | None = None
        self._depth = 0
        self._in_h2 = 0
        self._capture: str | None = None
        self._buffer: list[str] = []

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        tag = tag.lower()
        attributes = {name.lower(): value or "" for name, value in attrs}
        classes = attributes.get("class", "").split()
        if tag == "li":
            if not self._depth:
                if "b_algo" in classes:
                    self._finish()
                    self._current = {"title": "", "url": "", "snippet": ""}
                    self._depth = 1
                    self._in_h2 = 0
                return
            self._depth += 1
            return
        if self._current is None:
            return
        if tag == "h2":
            self._in_h2 += 1
        elif tag == "a" and self._in_h2 and not self._current["url"]:
            href = attributes.get("href", "")
            if href and not href.startswith(("javascript:", "#")):
                self._current["url"] = href
                self._capture = "title"
                self._buffer = []
        elif (
            tag == "p"
            and self._current["url"]
            and not self._current["snippet"]
            and self._capture is None
        ):
            self._capture = "snippet"
            self._buffer = []

    def handle_data(self, data: str) -> None:
        if self._capture is not None:
            self._buffer.append(data)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if (
            tag in {"a", "p"}
            and self._capture is not None
            and self._current is not None
        ):
            text = " ".join("".join(self._buffer).split())
            if self._capture == "title" and not text:
                self._current["url"] = ""  # an empty title is not a result
            else:
                self._current[self._capture] = text
            self._capture = None
            self._buffer = []
        elif tag == "h2" and self._in_h2:
            self._in_h2 -= 1
        elif tag == "li" and self._depth:
            self._depth -= 1
            if not self._depth:
                self._finish()

    def close(self) -> None:
        super().close()
        self._finish()

    def _finish(self) -> None:
        if self._current is not None and self._current.get("url"):
            self.results.append(self._current)
        self._current = None
        self._depth = 0
        self._in_h2 = 0
        self._capture = None
        self._buffer = []


def _target_url(href: str) -> str:
    """Unwrap DuckDuckGo and Bing redirect links; pass other links through."""
    if not href:
        return ""
    if href.startswith("//"):
        href = "https:" + href
    try:
        parsed = urlsplit(href)
    except ValueError:
        return href
    host = parsed.hostname or ""
    if host.endswith("duckduckgo.com"):
        target = parse_qs(parsed.query).get("uddg")
        if target:
            return unquote(target[0])
    if host.endswith("bing.com") and parsed.path.startswith("/ck/a"):
        target = parse_qs(parsed.query).get("u")
        if target:
            encoded = target[0]
            if encoded.startswith("a1"):
                encoded = encoded[2:]
            try:
                padded = encoded + "=" * (-len(encoded) % 4)
                return base64.urlsafe_b64decode(padded).decode("utf-8", "replace")
            except (ValueError, base64.binascii.Error):
                pass
    return href


def _clean(rows: list[dict[str, str]], limit: int) -> list[dict[str, str]]:
    cleaned: list[dict[str, str]] = []
    for row in rows:
        url = _target_url(row.get("url", ""))
        if not url.startswith(("http://", "https://")):
            continue
        snippet = row.get("snippet", "")
        # Bing appends the "Read more" link text to its snippets.
        snippet = re.sub(r"\s*(?:…|\.\.\.)?\s*Read more\s*$", "", snippet)
        cleaned.append(
            {
                "title": " ".join(row.get("title", "").split()) or "(untitled)",
                "url": url,
                "snippet": snippet[:_SNIPPET_CHARS],
            }
        )
        if len(cleaned) >= limit:
            break
    return cleaned


async def _duckduckgo(
    client: _HttpClient, query: str, limit: int
) -> list[dict[str, str]]:
    endpoint = os.environ.get("DEEPCODE_WEB_SEARCH_URL", _DUCKDUCKGO)
    response = await client.get(
        endpoint,
        params={"q": query, "kl": "wt-wt"},
        headers={"User-Agent": _USER_AGENT, "Accept-Language": "en-US,en;q=0.8"},
        accepted_content_types=("text/html", "text/plain"),
    )
    parser = _ResultParser()
    parser.feed(response.text())
    parser.close()
    return _clean(parser.results, limit)


def _on_topic(rows: list[dict[str, str]], query: str) -> list[dict[str, str]]:
    """No rows, when not one is about the query.

    Bing answers a visitor it takes for a bot with pages about something else.
    A row is about the query with more than a third of its words or, as Chinese
    has no spaces to tell words by, with two of its pairs of characters.
    """
    lowered = query.lower()
    words = set(re.findall(r"[a-z0-9]{3,}", lowered))
    pairs = set(re.findall(r"(?=([\u4e00-\u9fff]{2}))", lowered))
    if pairs:  # the year alone does not make a page about the query
        words = {word for word in words if not word.isdigit()}

    def matches(row: dict[str, str]) -> bool:
        text = " ".join(row.values()).lower()
        return sum(word in text for word in words) * 3 > len(words) or (
            bool(pairs) and sum(pair in text for pair in pairs) >= min(2, len(pairs))
        )

    return rows if not (words or pairs) or any(map(matches, rows)) else []


async def _bing(client: _HttpClient, query: str, limit: int) -> list[dict[str, str]]:
    response = await client.get(
        _BING,
        params={"q": query, "setlang": "en"},
        headers={"User-Agent": _USER_AGENT, "Accept-Language": "en-US,en;q=0.8"},
        accepted_content_types=("text/html", "text/plain"),
    )
    parser = _BingParser()
    parser.feed(response.text())
    parser.close()
    return _on_topic(_clean(parser.results, limit), query)


async def _exa_search(
    poster: _JsonPoster, query: str, limit: int
) -> list[dict[str, str]]:
    """Ask Exa's public MCP server; it needs no key but limits how often."""

    response = await poster.post_json(
        _EXA_SEARCH,
        headers={"Accept": "application/json, text/event-stream"},
        body={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "web_search_exa",
                "arguments": {"query": query, "numResults": limit},
            },
        },
    )
    result = response.get("result")
    if not isinstance(result, dict) or result.get("isError"):
        raise SafeHttpError("search refused, most likely by its free rate limit")
    text = "\n".join(
        str(part.get("text") or "") for part in result.get("content") or ()
    )
    rows = [
        {
            "title": match["title"],
            "url": match["url"],
            "snippet": " ".join(match["rest"].partition("Highlights:")[2].split()),
        }
        for match in map(_EXA_RESULT.match, text.split("\n\n---\n\n"))
        if match
    ]
    return _clean(rows, limit)


async def _deepseek_search(
    poster: _JsonPoster, api_key: str, query: str, limit: int
) -> list[dict[str, str]]:
    """Ask the DeepSeek Search API; the key stays inside the request headers."""

    payload = {
        "query": query[:_DEEPSEEK_QUERY_CHARS],
        "count": max(1, min(_MAX_RESULTS, limit)),
        "need_content": False,
    }
    response = await poster.post_json(
        _DEEPSEEK_SEARCH,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Accept": "application/json",
        },
        body=payload,
    )
    rows = response.get("results")
    if not isinstance(rows, list):
        return []
    parsed: list[dict[str, str]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        parsed.append(
            {
                "title": " ".join(
                    str(row.get("title") or row.get("name") or "").split()
                ),
                "url": str(row.get("url") or row.get("link") or ""),
                # API snippets embed newlines; the HTML parsers already
                # collapse whitespace, so match that shape here.
                "snippet": " ".join(
                    str(
                        row.get("snippet")
                        or row.get("summary")
                        or row.get("content")
                        or ""
                    ).split()
                ),
            }
        )
    return _clean(parsed, limit)


@tool_parameters(
    {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Search query, in natural language or keywords.",
                "maxLength": _MAX_QUERY_CHARS,
            },
            "max_results": {
                "type": "integer",
                "description": f"How many results to return (default 6, max {_MAX_RESULTS}).",
            },
        },
        "required": ["query"],
    }
)
class WebSearchTool(Tool):
    """Search the public web and return titles, URLs, and snippets."""

    def __init__(
        self,
        *,
        client: _HttpClient | None = None,
        search_api: _JsonPoster | None = None,
        api_key: str | None = None,
    ):
        self._client = client
        self._search_api = search_api
        # ``None`` resolves the configured DeepSeek key lazily at call time;
        # ``""`` disables the API engines explicitly (tests, air-gapped hosts).
        self._api_key = api_key

    @property
    def name(self) -> str:
        return "web_search"

    @property
    def description(self) -> str:
        return (
            "Search the public web. Returns result titles, URLs, and snippets. "
            "Use it when you do not know a URL or need current information; use "
            "web_fetch to read a page you already know."
        )

    @property
    def read_only(self) -> bool:
        return True

    async def execute(self, **kwargs: Any) -> Any:
        query = " ".join(str(kwargs.get("query") or "").split())
        if not query:
            return "Error: query is required."
        query = query[:_MAX_QUERY_CHARS]
        try:
            limit = int(kwargs.get("max_results") or 6)
        except (TypeError, ValueError):
            limit = 6
        limit = max(1, min(_MAX_RESULTS, limit))

        client = self._client or SafeHttpClient()
        engines: list[tuple[str, Any]] = []
        if os.environ.get("DEEPCODE_WEB_SEARCH_URL"):
            engines.append(
                ("the configured endpoint", lambda: _duckduckgo(client, query, limit))
            )
        else:
            api_key = (
                self._api_key
                if self._api_key is not None
                else await asyncio.to_thread(resolve_search_api_key)
            )
            poster = self._search_api or _AiohttpJsonPoster()
            if api_key:
                engines.append(
                    (
                        "DeepSeek",
                        lambda poster=poster, key=api_key: _deepseek_search(
                            poster, key, query, limit
                        ),
                    )
                )
            if self._api_key != "":
                engines.append(("Exa", lambda: _exa_search(poster, query, limit)))
            engines.append(("DuckDuckGo", lambda: _duckduckgo(client, query, limit)))
            engines.append(("Bing", lambda: _bing(client, query, limit)))
        errors: list[str] = []
        for name, engine in engines:
            try:
                results = await engine()
            except SafeHttpError as exc:
                errors.append(
                    f"{name}: request failed"
                    if name == "DeepSeek"
                    else f"{name}: {exc}"
                )
                continue
            except Exception:  # noqa: BLE001 - network failures are tool data
                errors.append(f"{name}: request failed")
                continue
            if results:
                return self._render(results)
            errors.append(f"{name}: no results")

        return self._failure(
            "no results were returned (" + "; ".join(errors) + "); try a shorter query"
        )

    @staticmethod
    def _render(results: list[dict[str, str]]) -> ToolResult:
        lines: list[str] = []
        for index, result in enumerate(results, 1):
            lines.append(f"{index}. {result['title']}")
            lines.append(f"   {result['url']}")
            if result["snippet"]:
                lines.append(f"   {result['snippet']}")
        return ToolResult("\n".join(lines), metadata={"results": len(results)})

    @staticmethod
    def _failure(reason: str) -> ToolResult:
        return ToolResult(
            f"Error: {reason}. Fall back to web_fetch for a known URL, or use "
            "the Playwright MCP server for a full browser search.",
            is_error=True,
        )
