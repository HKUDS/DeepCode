from __future__ import annotations

import asyncio
import socket
import time
import traceback
from types import SimpleNamespace

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from core.network import safe_http
from core.network.safe_http import (
    NetworkTransportError,
    PublicResolver,
    ResponseTooLargeError,
    SafeHttpClient,
    SafeHttpPolicy,
    UnsafeUrlError,
    is_domain_allowed,
    is_public_ip,
    validate_public_url,
)
from tools.pdf_downloader import download_file


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "http://user:pass@example.com/",
        "http://127.0.0.1/",
        "http://[::1]/",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.1/",
        "http://198.18.0.1/",  # a proxy's fake IP, named directly
        "http://１２７.0.0.1/",  # full-width digits name an address too
        "http://[v1.a:b.localhost]/",  # not an address, yet never resolved
        "http://①⑥⑨.254.169.254/",
        "http://0177.0.0.1/",  # 127 in octal to a proxy, 177 to macOS
        "http://0x7f.1/",
        "http://%31%32%37.0.0.1/",
        "http://[64:ff9b::127.0.0.1]/",  # NAT64-tunnelled loopback
        "http://[64:ff9b::169.254.169.254]/",  # NAT64-tunnelled metadata
        "http://[::127.0.0.1]/",  # deprecated IPv4-compatible form
        "https://example.com:22/",
        "https://example.com\\@127.0.0.1/",
        "https://exa mple.com/",
    ],
)
def test_validate_public_url_rejects_unsafe_targets(url: str) -> None:
    with pytest.raises(UnsafeUrlError):
        validate_public_url(url)


def test_validate_public_url_canonicalizes_and_removes_fragment() -> None:
    assert (
        validate_public_url("HTTPS://Example.COM/docs?q=1#secret")
        == "https://Example.COM/docs?q=1"
    )


def test_validate_public_url_rejects_oversized_url() -> None:
    with pytest.raises(UnsafeUrlError, match="length limit"):
        validate_public_url(
            "https://example.com/" + "x" * 100,
            max_url_characters=64,
        )


def test_domain_policy_is_boundary_aware_and_deny_wins() -> None:
    assert is_domain_allowed("docs.example.com", allowed_domains=("example.com",))
    assert not is_domain_allowed(
        "example.com.evil.test", allowed_domains=("example.com",)
    )
    assert not is_domain_allowed(
        "private.example.com",
        allowed_domains=("example.com",),
        blocked_domains=("private.example.com",),
    )


@pytest.mark.parametrize(
    ("address", "expected"),
    [
        ("8.8.8.8", True),
        ("2606:4700:4700::1111", True),
        ("127.0.0.1", False),
        ("192.168.1.1", False),
        ("169.254.169.254", False),
        ("::ffff:127.0.0.1", False),
        ("192.0.2.1", False),
        ("64:ff9b::127.0.0.1", False),  # NAT64 + loopback
        ("64:ff9b::100.64.0.1", False),  # NAT64 + CGNAT
        ("64:ff9b::808:808", True),  # NAT64 + public: DNS64 result stays usable
        ("64:ff9b:1::8.8.8.8", False),  # RFC 8215 local-use prefix
        ("::127.0.0.1", False),  # IPv4-compatible form
        ("::169.254.169.254", False),
        ("::ffff:0:127.0.0.1", False),  # SIIT IPv4-translated (RFC 2765)
        ("::ffff:0:169.254.169.254", False),
        ("::ffff:0:8.8.8.8", True),  # classified by its embedded address
        ("4000::1", False),  # reserved: outside the 2000::/3 global unicast
        ("fe00::1", False),
        ("::1:0:0:1", False),
        ("fec0::1", False),  # deprecated site-local: an internal network
        ("ff02::1", False),  # multicast is never one host to connect to
        ("224.0.0.1", False),
        ("239.1.1.1", False),
    ],
)
def test_public_ip_classification(address: str, expected: bool) -> None:
    assert is_public_ip(address) is expected


@pytest.mark.asyncio
async def test_public_resolver_rejects_if_any_resolution_is_private(
    monkeypatch,
) -> None:
    loop = asyncio.get_running_loop()

    async def fake_getaddrinfo(*args, **kwargs):  # type: ignore[no-untyped-def]
        return [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443)),
        ]

    monkeypatch.setattr(loop, "getaddrinfo", fake_getaddrinfo)
    with pytest.raises(OSError, match="non-public"):
        await PublicResolver().resolve("example.com", 443)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "answer",
    ["64:ff9b::169.254.169.254", "::ffff:0:169.254.169.254"],  # NAT64, SIIT
)
async def test_public_resolver_rejects_tunnelled_private_address(
    monkeypatch, answer: str
) -> None:
    """IPv6 answers that embed an IPv4 target must be classified by it."""
    loop = asyncio.get_running_loop()

    async def fake_getaddrinfo(*args, **kwargs):  # type: ignore[no-untyped-def]
        return [
            (
                socket.AF_INET6,
                socket.SOCK_STREAM,
                6,
                "",
                (answer, 443, 0, 0),
            ),
        ]

    monkeypatch.setattr(loop, "getaddrinfo", fake_getaddrinfo)
    with pytest.raises(OSError, match="non-public"):
        await PublicResolver().resolve("metadata.example.com", 443)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("answers", "expected"),
    [
        (["93.184.216.34"], "93.184.216.34"),
        (["192.168.1.1"], "non-public"),  # a public name for a private host
        (["93.184.216.34", "127.0.0.1"], "non-public"),
        (["198.18.0.9"], "non-public"),
        (["93.184.216.34 10.0.0.1"], "non-public"),  # a proxy may take either
        (["93.184.216.34 ::1"], "non-public"),
        (["93.184.216.34 2001::1"], "93.184.216.34"),  # a forged IPv6 answer
        ([None], "no lookup found it"),
        # so many that the reply is not read to its end
        (["93.184.216.34 " * 3_000, None], "non-public"),
    ],
)
async def test_public_resolver_checks_the_address_behind_a_fake_ip(
    monkeypatch, answers: list[str | None], expected: str
) -> None:
    """A proxy app's 198.18.x.x answer is replaced, never trusted or connected to."""
    loop = asyncio.get_running_loop()
    asked: list[str] = []

    async def fake_getaddrinfo(*args, **kwargs):  # type: ignore[no-untyped-def]
        return [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("198.18.1.98", 443)),
            (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("fc00::62", 443, 0, 0)),
        ]

    def lookup(answer: str | None):  # type: ignore[no-untyped-def]
        async def reply(request: web.Request) -> web.Response:
            asked.append(request.query["name"])
            if answer is None:
                return web.Response(status=503)
            alias = {"type": 5, "data": "alias.example.net."}
            records = [
                {"type": 28 if ":" in address else 1, "data": address}
                for address in answer.split()
                if (":" in address) == (request.query["type"] == "AAAA")
            ]
            return web.json_response({"Answer": [alias, *records]})

        return reply

    app = web.Application()
    for index, answer in enumerate(answers):
        app.router.add_get(f"/{index}", lookup(answer))
    async with TestServer(app) as server:
        monkeypatch.setattr(
            safe_http,
            "_DNS_OVER_HTTPS",
            tuple(
                f"http://127.0.0.1:{server.port}/{index}"
                for index in range(len(answers))
            ),
        )
        monkeypatch.setattr(loop, "getaddrinfo", fake_getaddrinfo)
        if expected[0].isdigit():
            [found] = await PublicResolver().resolve("example.com", 443)
            assert (found["host"], found["port"]) == (expected, 443)
        else:
            with pytest.raises(OSError, match=expected):
                await PublicResolver().resolve("example.com", 443)
    assert asked == ["example.com"] * len(answers) * 2  # IPv4 and IPv6


@pytest.mark.asyncio
async def test_the_address_that_answers_first_is_used(monkeypatch) -> None:
    """Of two real addresses one may be dead from here: do not wait for it."""

    async def connect(address, port, *, ssl, server_hostname):  # type: ignore[no-untyped-def]
        assert (port, server_hostname) == (443, "example.com")
        if address == "192.0.2.1":
            await asyncio.sleep(60)
        if address == "192.0.2.2":
            raise ConnectionRefusedError
        return None, SimpleNamespace(close=lambda: None)

    monkeypatch.setattr(asyncio, "open_connection", connect)
    first = safe_http._first_to_answer  # noqa: SLF001
    three = ["192.0.2.1", "192.0.2.2", "192.0.2.3"]
    assert await first("example.com", 443, three) == ["192.0.2.3"]
    assert await first("example.com", 443, ["192.0.2.2"]) == ["192.0.2.2"]


@pytest.mark.asyncio
async def test_the_users_proxy_is_used_after_a_check_of_the_name(
    monkeypatch, tmp_path
) -> None:
    asked: list[str] = []

    async def proxy(reader, writer) -> None:  # type: ignore[no-untyped-def]
        asked.append((await reader.readuntil(b"\r\n\r\n")).decode())
        if asked[-1].startswith("CONNECT broken."):
            writer.write(b"SSH-2.0-OpenSSH\r\n\r\n")
        status = b"407 No" if asked[-1].startswith("CONNECT") else b"200 OK"
        writer.write(
            b"HTTP/1.1 " + status + b"\r\nContent-Type: text/plain\r\n"
            b"Content-Length: 2\r\nConnection: close\r\n\r\nok"
        )
        await writer.drain()
        writer.close()

    lookup = socket.getaddrinfo

    def answers(host, port, *args, **kwargs):  # type: ignore[no-untyped-def]
        if host in ("only-the-proxy-knows.example", "filtered.example", "many.example"):
            raise socket.gaierror("unknown")
        known = {
            "page.example": "93.184.216.34",
            "forged.example": "93.184.216.34",
            "broken.example": "93.184.216.34",
            "inside.example": "10.0.0.1",
        }
        found = lookup(known.get(host, "127.0.0.1"), port, *args, **kwargs)
        if host == "forged.example":  # what a blocked site gets, beside its own
            one = socket.SOCK_STREAM
            found = [(socket.AF_INET6, one, 6, "", ("2001::1", port, 0, 0)), *found]
        return found

    monkeypatch.setattr(socket, "getaddrinfo", answers)
    bypassed: set[str] = {"127.0.0.1"}
    monkeypatch.setattr(safe_http, "proxy_bypass", bypassed.__contains__)

    async def public_lookup(request: web.Request) -> web.Response:
        # A router that hides private answers hides them from this computer only.
        found = [{"type": 1, "data": "192.168.1.1"}]
        if request.query["name"] == "many.example":
            found *= 3_000
        known = request.query["name"] in ("filtered.example", "many.example")
        return web.json_response({"Answer": found} if known else {"Status": 3})

    app = web.Application()
    app.router.add_get("/", public_lookup)
    names = TestServer(app)
    await names.start_server()
    monkeypatch.setattr(safe_http, "_DNS_OVER_HTTPS", (str(names.make_url("/")),))
    server = await asyncio.start_server(proxy, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    setting = {"http": f"http://me:secret@proxy.example.:{port}"}
    setting["https"] = setting["http"]
    monkeypatch.setattr(safe_http, "getproxies", lambda: setting)
    client = SafeHttpClient(SafeHttpPolicy(allowed_ports=frozenset({80, 443, port})))

    for name in ("page.example", "only-the-proxy-knows.example", "forged.example"):
        assert (await client.get(f"http://{name}/a")).text() == "ok"
        request = asked.pop()
        assert request.startswith(f"GET http://{name}/a HTTP/1.1")
        assert "Proxy-Authorization: Basic" in request

    # A proxy that refuses must not bring its password into a message or a log.
    with pytest.raises(NetworkTransportError, match="answered HTTP 407") as refusal:
        await client.get("https://page.example/")
    assert "secret" not in "".join(traceback.format_exception(refusal.value))
    saved = await download_file("https://page.example/a.pdf", str(tmp_path / "a.pdf"))
    assert saved["error"] == "Network error: the proxy answered HTTP 407"
    saved = await download_file("https://broken.example/a", str(tmp_path / "a.pdf"))
    assert "HTTP 400" in saved["error"] and "secret" not in saved["error"]
    asked.clear()
    for name in ("filtered.example", "many.example"):
        with pytest.raises(UnsafeUrlError):
            await client.get(f"http://{name}/")

    bypassed.update({"proxy.example", "proxy.example."})
    for url in ("http://inside.example/", f"http://proxy.example:{port}/"):
        with pytest.raises(UnsafeUrlError):
            await client.get(url)
    assert not asked

    await names.close()
    server.close()
    await server.wait_closed()
    with pytest.raises(NetworkTransportError, match="does not answer") as failure:
        await client.get("http://page.example/")
    assert "secret" not in str(failure.value)


def test_cross_origin_redirect_drops_credentials_and_custom_headers() -> None:
    headers = {
        "Accept": "application/json",
        "X-Subscription-Token": "secret",
        "X-Custom": "value",
    }
    assert safe_http._headers_after_redirect(  # noqa: SLF001
        headers,
        "https://api.example.com/start",
        "https://other.example.com/end",
    ) == {"Accept": "application/json"}
    assert (
        safe_http._headers_after_redirect(  # noqa: SLF001
            headers,
            "https://api.example.com/start",
            "https://api.example.com/end",
        )
        == headers
    )


class _FakeContent:
    def __init__(self, chunks: list[bytes]) -> None:
        self._chunks = chunks

    async def iter_chunked(self, _size: int):
        for chunk in self._chunks:
            yield chunk


class _FakeResponse:
    def __init__(self, chunks: list[bytes], headers=None) -> None:
        self.content = _FakeContent(chunks)
        self.headers = headers or {}


class _RedirectResponse:
    status = 302
    headers = {"Location": "/" + "x" * 100}

    def release(self) -> None:
        return None


class _RedirectSession:
    async def request(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        return _RedirectResponse()


@pytest.mark.asyncio
async def test_response_limit_applies_to_streamed_decoded_bytes() -> None:
    response = _FakeResponse([b"1234", b"5678"])
    with pytest.raises(ResponseTooLargeError):
        await safe_http.read_limited_body(response, 7)


@pytest.mark.asyncio
async def test_client_blocks_loopback_before_opening_a_connection() -> None:
    with pytest.raises(UnsafeUrlError):
        await SafeHttpClient().get("http://127.0.0.1:80/private")


@pytest.mark.asyncio
async def test_client_rejects_oversized_url_before_opening_a_connection() -> None:
    client = SafeHttpClient(SafeHttpPolicy(max_url_characters=64))

    with pytest.raises(UnsafeUrlError, match="length limit"):
        await client.get("https://example.com/" + "x" * 100)


@pytest.mark.asyncio
async def test_client_bounds_url_after_rendering_query_parameters() -> None:
    client = SafeHttpClient(SafeHttpPolicy(max_url_characters=64))

    with pytest.raises(UnsafeUrlError, match="length limit"):
        await client.get(
            "https://example.com/search",
            params={"q": "x" * 100},
        )


@pytest.mark.asyncio
async def test_client_rejects_oversized_redirect_before_following_it() -> None:
    client = SafeHttpClient(SafeHttpPolicy(max_url_characters=64))

    with pytest.raises(UnsafeUrlError, match="length limit"):
        await client._request_with_redirects(  # noqa: SLF001
            _RedirectSession(),  # type: ignore[arg-type]
            "https://example.com/start",
            params=None,
            headers={},
            allowed_domains=(),
            blocked_domains=(),
        )


@pytest.mark.parametrize("charset", ["punycode", "Puny_Code", "idna", "undefined", "x"])
def test_a_page_cannot_choose_a_charset_that_takes_minutes(charset) -> None:
    page = safe_http.SafeHttpResponse(
        "https://a.example", 200, "text/plain", b"ok-" + b"a" * 300_000, charset
    )
    began = time.monotonic()
    assert page.text().startswith("ok-")
    assert time.monotonic() - began < 1


@pytest.mark.parametrize(
    ("charset", "body"),
    [("utf-7", b"ok +2AA-"), ("raw_unicode_escape", b"ok \\ud800"), ("a\0", b"ok")],
)
def test_a_page_cannot_hold_text_that_no_session_can_store(charset, body) -> None:
    page = safe_http.SafeHttpResponse(
        "https://a.example", 200, "text/plain", body, charset
    )
    assert page.text().encode("utf-8").startswith(b"ok")
