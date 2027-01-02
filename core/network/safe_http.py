"""Fail-closed HTTP transport for untrusted web URLs.

This module owns network safety; search adapters and agent tools do not each
invent their own URL checks.  Connections resolve through ``PublicResolver``
so a hostname cannot pass validation and then DNS-rebind to a private address.
Every redirect is validated again before it is followed.  A proxy the user has
set is used; it looks names up itself, so ``public_proxy`` checks them first.
"""

from __future__ import annotations

import asyncio
import codecs
import ipaddress
import json
import re
import socket
import ssl
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlencode, urljoin, urlsplit, urlunsplit
from urllib.request import getproxies, proxy_bypass

import aiohttp
from yarl import URL

from core.network.hostnames import is_domain_allowed, normalize_domain


class SafeHttpError(RuntimeError):
    """Base error safe to return as tool data."""


class UnsafeUrlError(SafeHttpError):
    """The requested URL violates the network policy."""


class HttpStatusError(SafeHttpError):
    def __init__(self, status: int) -> None:
        self.status = status
        super().__init__(f"remote server returned HTTP {status}")


class ResponseTooLargeError(SafeHttpError):
    """The decoded response exceeded the configured byte boundary."""


class UnexpectedContentTypeError(SafeHttpError):
    """The response media type is not accepted by this caller."""


class NetworkTransportError(SafeHttpError):
    """The connection failed without exposing request credentials."""


DEFAULT_MAX_URL_CHARACTERS = 8_192

# IPv6 prefixes that tunnel an IPv4 target instead of naming a public host.
_NAT64_WELL_KNOWN = ipaddress.IPv6Network("64:ff9b::/96")  # RFC 6052
_NAT64_LOCAL_USE = ipaddress.IPv6Network("64:ff9b:1::/48")  # RFC 8215
_IPV4_COMPATIBLE = ipaddress.IPv6Network("::/96")  # RFC 4291, deprecated form
_IPV4_TRANSLATED = ipaddress.IPv6Network("::ffff:0:0:0/96")  # RFC 2765 SIIT

# Proxy apps in "fake IP" mode (Clash, Surge, sing-box) answer every name from
# this range (RFC 2544) and forward the connection by name.
_FAKE_IP = ipaddress.IPv4Network("198.18.0.0/15")
# What lookups from inside mainland China get as the IPv6 address of a blocked
# site. It leads nowhere, so it says nothing against the site.
_FORGED_IPV6 = ipaddress.IPv6Network("2001::/32")
_DNS_OVER_HTTPS = ("https://1.1.1.1/dns-query", "https://223.5.5.5/resolve")


@dataclass(frozen=True, slots=True)
class SafeHttpPolicy:
    """Central, configurable limits for outbound web requests."""

    total_timeout_seconds: float = 30.0
    connect_timeout_seconds: float = 10.0
    max_redirects: int = 5
    max_response_bytes: int = 1024 * 1024
    max_url_characters: int = DEFAULT_MAX_URL_CHARACTERS
    allowed_ports: frozenset[int] = field(default_factory=lambda: frozenset({80, 443}))
    accepted_content_types: tuple[str, ...] = (
        "text/",
        "application/json",
        "application/xhtml+xml",
    )
    allow_https_downgrade: bool = False

    def __post_init__(self) -> None:
        if self.total_timeout_seconds <= 0 or self.connect_timeout_seconds <= 0:
            raise ValueError("HTTP timeouts must be positive")
        if self.max_redirects < 0:
            raise ValueError("max_redirects must not be negative")
        if self.max_response_bytes < 1:
            raise ValueError("max_response_bytes must be positive")
        if (
            isinstance(self.max_url_characters, bool)
            or not isinstance(self.max_url_characters, int)
            or self.max_url_characters < 1
        ):
            raise ValueError("max_url_characters must be a positive integer")
        if not self.allowed_ports or any(
            isinstance(port, bool)
            or not isinstance(port, int)
            or not 1 <= port <= 65535
            for port in self.allowed_ports
        ):
            raise ValueError("allowed_ports must contain valid TCP ports")
        if not self.accepted_content_types:
            raise ValueError("accepted_content_types must not be empty")


@dataclass(frozen=True, slots=True)
class SafeHttpResponse:
    url: str
    status: int
    content_type: str
    body: bytes
    charset: str | None = None

    def text(self) -> str:
        encoding = self.charset or "utf-8"
        try:
            # Codecs for host names, not pages: punycode takes minutes for 1 MB.
            if codecs.lookup(encoding).name in {"punycode", "idna"}:
                raise LookupError(encoding)
            text = self.body.decode(encoding, errors="replace")
        except (LookupError, ValueError):
            text = self.body.decode("utf-8", errors="replace")
        # UTF-7 can spell half a character, which no file or request can hold.
        return text.encode("utf-8", errors="replace").decode("utf-8")

    def json(self) -> Any:
        try:
            return json.loads(self.text())
        except (TypeError, ValueError) as exc:
            raise SafeHttpError("remote server returned invalid JSON") from exc


def _as_ip(value: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        parsed = ipaddress.ip_address(value)
    except ValueError:
        return None
    if isinstance(parsed, ipaddress.IPv6Address) and parsed.ipv4_mapped is not None:
        return parsed.ipv4_mapped
    return parsed


def is_public_ip(value: str | ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    address = _as_ip(value) if isinstance(value, str) else value
    if address is None:
        return False
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is not None:
            address = address.ipv4_mapped
        elif address in _NAT64_LOCAL_USE:
            # RFC 8215 local-use prefix: never a public destination.
            return False
        elif (
            address in _NAT64_WELL_KNOWN
            or address in _IPV4_COMPATIBLE
            or address in _IPV4_TRANSLATED
        ):
            # NAT64 (RFC 6052 /96 layout), the deprecated IPv4-compatible
            # form and SIIT all tunnel an IPv4 target, so ``64:ff9b::127.0.0.1``,
            # ``::127.0.0.1`` and ``::ffff:0:127.0.0.1`` would otherwise pass as
            # global. Classify the embedded address instead. The address used
            # for connecting is unchanged.
            address = ipaddress.IPv4Address(int(address) & 0xFFFFFFFF)
    # ``is_global`` alone admits reserved IPv6 space outside 2000::/3, the
    # deprecated site-local fec0::/10 (an internal network) and multicast.
    return (
        address.is_global
        and not address.is_reserved
        and not address.is_multicast
        and not getattr(address, "is_site_local", False)
    )


def url_address(url: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """The IP address a URL names, however its digits are written.

    Read the way the connection will be: yarl takes full-width digits for an
    address, which ``ipaddress`` does not, and an address is never resolved.
    aiohttp takes any host with a colon for one, so that must be a real one, and
    so must what ends in a number or hides behind ``%``: a proxy may read
    ``0177.0.0.1`` as another address than this computer does.
    """
    host = (URL(url).raw_host or "").rstrip(".")
    address = _as_ip(host)
    if address is None and re.search(r"[:%]|(?:^|\.)(?:\d+|0x[\da-f]*)$", host, re.I):
        raise ValueError("URL host is not a valid address")
    return address


def validate_public_url(
    url: str,
    *,
    allowed_ports: frozenset[int] = frozenset({80, 443}),
    allowed_domains: tuple[str, ...] = (),
    blocked_domains: tuple[str, ...] = (),
    max_url_characters: int = DEFAULT_MAX_URL_CHARACTERS,
) -> str:
    """Validate URL syntax and policy before DNS or socket activity."""

    if not isinstance(url, str) or not url.strip():
        raise UnsafeUrlError("URL must be a non-empty string")
    if (
        isinstance(max_url_characters, bool)
        or not isinstance(max_url_characters, int)
        or max_url_characters < 1
    ):
        raise ValueError("max_url_characters must be a positive integer")
    value = url.strip()
    if len(value) > max_url_characters:
        raise UnsafeUrlError("URL exceeds the configured length limit")
    if any(character.isspace() or ord(character) < 32 for character in value):
        raise UnsafeUrlError("URL must not contain whitespace or control characters")
    try:
        parsed = urlsplit(value)
        port = parsed.port
        literal = url_address(value)
    except ValueError as exc:
        raise UnsafeUrlError("URL contains an invalid port or host") from exc
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"} or not parsed.hostname:
        raise UnsafeUrlError("only HTTP and HTTPS URLs are supported")
    if parsed.username is not None or parsed.password is not None:
        raise UnsafeUrlError("URL credentials are not allowed")
    hostname = parsed.hostname.rstrip(".")
    if literal is not None:
        if not is_public_ip(literal):
            raise UnsafeUrlError("URL host must use a public address")
        canonical_host = str(literal)
    else:
        try:
            canonical_host = normalize_domain(hostname)
        except (TypeError, ValueError) as exc:
            raise UnsafeUrlError("URL hostname is invalid") from exc
    effective_port = port or (443 if scheme == "https" else 80)
    if effective_port not in allowed_ports:
        raise UnsafeUrlError("URL port is not allowed by network policy")
    if not is_domain_allowed(
        canonical_host,
        allowed_domains=allowed_domains,
        blocked_domains=blocked_domains,
    ):
        raise UnsafeUrlError("URL hostname is not allowed by network policy")
    # Fragments never reach the server and do not belong in canonical records.
    return urlunsplit((scheme, parsed.netloc, parsed.path or "/", parsed.query, ""))


def _proxy_url(value: str) -> URL | None:
    """A proxy setting as a URL; None for SOCKS, which aiohttp does not speak."""
    try:
        proxy = URL(value if "://" in value else f"http://{value}")
        return proxy if proxy.scheme in {"http", "https"} and proxy.host else None
    except ValueError:
        return None


def user_proxy(url: str) -> URL | None:
    """The proxy for ``url`` from the environment or else the system settings."""
    target, proxies = URL(url), getproxies()
    if proxy_bypass(target.raw_host or ""):
        return None
    return _proxy_url(proxies.get(target.scheme) or proxies.get("all") or "")


def _is_proxy(host: str | None, port: int | None) -> bool:
    """Whether this is the address of a proxy itself, which may be a local one."""
    address = ((host or "").rstrip("."), port)
    found = (_proxy_url(value) for key, value in getproxies().items() if key != "no")
    return any(
        proxy and ((proxy.raw_host or "").rstrip("."), proxy.port) == address
        for proxy in found
    )


async def public_proxy(url: str) -> URL | None:
    """The user's proxy for ``url``, after a check of where its name leads.

    The proxy looks the name up by itself, out of ``PublicResolver``'s reach.
    So a name that leads into the local network is refused here. One that this
    computer cannot look up may be a public name for a private address, which
    many a router filters, so public resolvers are asked. Only a name they do
    not know either is left to the proxy: many a company network is so.
    """
    target = URL(url)
    proxy = await asyncio.to_thread(user_proxy, url)
    if proxy is None:
        if _is_proxy(target.raw_host, target.port):
            raise UnsafeUrlError("URL host must use a public address")
        return None
    try:
        async with asyncio.timeout(5.0):
            await PublicResolver().resolve(target.raw_host or "")
    except (socket.gaierror, TimeoutError):
        if not all(map(is_public_ip, await _real_addresses(target.raw_host or ""))):
            raise UnsafeUrlError("URL resolves to a non-public address") from None
    except OSError as exc:
        raise UnsafeUrlError(str(exc)) from exc
    return proxy


async def _real_addresses(host: str) -> list[str]:
    """The IPv4 addresses ``host`` really has, one from each public resolver.

    Two, because either can name a server that does not answer from here: a
    site in mainland China as seen from abroad, or a blocked one from inside.
    A name with a private address among its records, IPv6 ones too, comes back
    as that one: a proxy may connect to any of them.
    """

    async def ask(session: aiohttp.ClientSession, endpoint: str, kind: str) -> str:
        async with session.get(
            endpoint,
            params={"name": host, "type": kind},
            headers={"Accept": "application/dns-json"},
            allow_redirects=False,
            proxy=await asyncio.to_thread(user_proxy, endpoint),
        ) as response:
            response.raise_for_status()
            try:
                reply = json.loads(await read_limited_body(response, 64 * 1024))
            except ResponseTooLargeError:
                return "0.0.0.0"  # too many to check: no public address, so refused
        found = [a["data"] for a in reply["Answer"] if a["type"] in (1, 28)]
        private = [
            ip
            for ip in found
            if not is_public_ip(ip) and _as_ip(ip) not in _FORGED_IPV6
        ]
        return (private or [ip for ip in found if ":" not in ip])[0]

    timeout = aiohttp.ClientTimeout(total=4.0)
    async with aiohttp.ClientSession(timeout=timeout, trust_env=False) as session:
        answers = await asyncio.gather(
            *(
                ask(session, endpoint, kind)
                for endpoint in _DNS_OVER_HTTPS
                for kind in ("A", "AAAA")
            ),
            return_exceptions=True,
        )
    return [answer for answer in answers if isinstance(answer, str)]


async def _first_to_answer(host: str, port: int, addresses: list[str]) -> list[str]:
    """The address that proves it serves ``host`` first; all if none does."""
    context = ssl.create_default_context()

    async def shake_hands(address: str) -> str:
        _, writer = await asyncio.open_connection(
            address, port, ssl=context, server_hostname=host
        )
        writer.close()
        return address

    tasks = [asyncio.create_task(shake_hands(address)) for address in addresses]
    try:
        for finished in asyncio.as_completed(tasks, timeout=5.0):
            try:
                return [await finished]
            except (OSError, ssl.CertificateError):
                continue
        return addresses
    finally:
        for task in tasks:
            task.cancel()


class PublicResolver(aiohttp.abc.AbstractResolver):
    """Resolve only globally routable addresses, preventing DNS rebinding.

    A fake-IP answer says nothing about where the connection ends up, so the
    real address is looked up, checked, and connected to in its place.
    """

    async def resolve(
        self,
        host: str,
        port: int = 0,
        family: socket.AddressFamily = socket.AF_UNSPEC,
    ) -> list[dict[str, Any]]:
        loop = asyncio.get_running_loop()
        try:
            records = await loop.getaddrinfo(
                host,
                port,
                type=socket.SOCK_STREAM,
                family=family,
            )
        except OSError as exc:
            raise socket.gaierror("URL hostname could not be resolved") from exc
        addresses = [(kind, proto, ip[0], ip[1]) for kind, _, proto, _, ip in records]
        to_proxy = _is_proxy(host, port)  # ``public_proxy`` keeps pages off it
        if not to_proxy and any(_as_ip(ip) in _FAKE_IP for _, _, ip, _ in addresses):
            real = await _real_addresses(host)
            if not real:
                raise OSError("a proxy hides the URL's address and no lookup found it")
            if port == 443 and len(real) > 1 and all(map(is_public_ip, real)):
                real = await _first_to_answer(host, port, real)
            addresses = [(socket.AF_INET, socket.IPPROTO_TCP, ip, port) for ip in real]
        resolved: list[dict[str, Any]] = []
        seen: set[tuple[str, int]] = set()
        for resolved_family, protocol, ip, resolved_port in addresses:
            if _as_ip(ip) in _FORGED_IPV6:
                continue
            if not to_proxy and not is_public_ip(ip):
                raise OSError("URL resolves to a non-public address")
            key = (ip, resolved_port)
            if key in seen:
                continue
            seen.add(key)
            resolved.append(
                {
                    "hostname": host,
                    "host": ip,
                    "port": resolved_port,
                    "family": resolved_family,
                    "proto": protocol,
                    "flags": socket.AI_NUMERICHOST,
                }
            )
        if not resolved:
            raise OSError("URL hostname did not resolve")
        return resolved

    async def close(self) -> None:
        return None


_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
_CROSS_ORIGIN_HEADERS = frozenset({"accept", "accept-language", "user-agent"})
_FORBIDDEN_REQUEST_HEADERS = frozenset(
    {"host", "cookie", "proxy-authorization", "proxy-connection"}
)


def _origin(url: str) -> tuple[str, str, int]:
    parsed = urlsplit(url)
    scheme = parsed.scheme.lower()
    return (
        scheme,
        parsed.hostname.lower() if parsed.hostname else "",
        parsed.port or (443 if scheme == "https" else 80),
    )


def _url_with_params(
    url: str,
    params: Mapping[str, str | int] | None,
) -> str:
    """Render first-request parameters before enforcing the URL boundary."""

    if not params:
        return url
    parsed = urlsplit(url)
    try:
        encoded = urlencode(tuple(params.items()))
    except (TypeError, ValueError) as exc:
        raise SafeHttpError("request query parameters are invalid") from exc
    query = "&".join(part for part in (parsed.query, encoded) if part)
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, query, ""))


def _validate_request_headers(headers: Mapping[str, str]) -> dict[str, str]:
    clean: dict[str, str] = {}
    for raw_name, raw_value in headers.items():
        name = str(raw_name).strip()
        value = str(raw_value).strip()
        if not name or "\r" in name or "\n" in name:
            raise SafeHttpError("request header name is invalid")
        if "\r" in value or "\n" in value:
            raise SafeHttpError("request header value is invalid")
        if name.lower() in _FORBIDDEN_REQUEST_HEADERS:
            raise SafeHttpError(f"request header {name!r} is not allowed")
        clean[name] = value
    return clean


def _headers_after_redirect(
    headers: Mapping[str, str], previous_url: str, next_url: str
) -> dict[str, str]:
    if _origin(previous_url) == _origin(next_url):
        return dict(headers)
    # Treat every caller-supplied header as sensitive unless explicitly benign.
    return {
        name: value
        for name, value in headers.items()
        if name.lower() in _CROSS_ORIGIN_HEADERS
    }


def _content_type_allowed(content_type: str, accepted: tuple[str, ...]) -> bool:
    lowered = content_type.lower()
    return any(
        lowered.startswith(rule.lower())
        if rule.endswith("/")
        else lowered == rule.lower()
        for rule in accepted
    )


async def read_limited_body(response: Any, max_bytes: int) -> bytes:
    raw_length = response.headers.get("Content-Length")
    if raw_length is not None:
        try:
            if int(raw_length) > max_bytes:
                raise ResponseTooLargeError(
                    "response exceeds the configured byte limit"
                )
        except ValueError:
            pass
    body = bytearray()
    async for chunk in response.content.iter_chunked(min(64 * 1024, max_bytes + 1)):
        body.extend(chunk)
        if len(body) > max_bytes:
            raise ResponseTooLargeError("response exceeds the configured byte limit")
    return bytes(body)


class SafeHttpClient:
    """Small GET-only client with invariant SSRF and response protections."""

    def __init__(self, policy: SafeHttpPolicy | None = None) -> None:
        self.policy = policy or SafeHttpPolicy()

    async def get(
        self,
        url: str,
        *,
        params: Mapping[str, str | int] | None = None,
        headers: Mapping[str, str] | None = None,
        accepted_content_types: tuple[str, ...] | None = None,
        allowed_domains: tuple[str, ...] = (),
        blocked_domains: tuple[str, ...] = (),
    ) -> SafeHttpResponse:
        policy = self.policy
        current_url = validate_public_url(
            url,
            allowed_ports=policy.allowed_ports,
            allowed_domains=allowed_domains,
            blocked_domains=blocked_domains,
            max_url_characters=policy.max_url_characters,
        )
        current_url = validate_public_url(
            _url_with_params(current_url, params),
            allowed_ports=policy.allowed_ports,
            allowed_domains=allowed_domains,
            blocked_domains=blocked_domains,
            max_url_characters=policy.max_url_characters,
        )
        current_headers = _validate_request_headers(headers or {})
        accepted = accepted_content_types or policy.accepted_content_types
        timeout = aiohttp.ClientTimeout(
            total=policy.total_timeout_seconds,
            connect=policy.connect_timeout_seconds,
        )
        connector = aiohttp.TCPConnector(
            resolver=PublicResolver(),
            use_dns_cache=False,
            ttl_dns_cache=0,
        )
        try:
            async with aiohttp.ClientSession(
                connector=connector,
                timeout=timeout,
                cookie_jar=aiohttp.DummyCookieJar(),
                trust_env=False,
                auto_decompress=True,
            ) as session:
                response = await self._request_with_redirects(
                    session,
                    current_url,
                    params=None,
                    headers=current_headers,
                    allowed_domains=allowed_domains,
                    blocked_domains=blocked_domains,
                )
                try:
                    if not 200 <= response.status < 300:
                        raise HttpStatusError(response.status)
                    content_type = response.content_type.lower()
                    if not _content_type_allowed(content_type, accepted):
                        raise UnexpectedContentTypeError(
                            f"response content type {content_type!r} is not accepted"
                        )
                    body = await read_limited_body(response, policy.max_response_bytes)
                    return SafeHttpResponse(
                        url=str(response.url),
                        status=response.status,
                        content_type=content_type,
                        body=body,
                        charset=response.charset,
                    )
                finally:
                    response.release()
        except SafeHttpError:
            raise
        except aiohttp.ClientProxyConnectionError as exc:
            raise NetworkTransportError(
                "web request failed: the proxy set on this computer does not answer"
            ) from exc
        except aiohttp.ClientHttpProxyError as exc:
            # Not chained: its text holds the proxy's user name and password.
            raise NetworkTransportError(
                f"web request failed: the proxy answered HTTP {exc.status}"
            ) from None
        except aiohttp.ClientConnectorDNSError as exc:
            raise NetworkTransportError(f"web request failed: {exc.os_error}") from exc
        except (
            aiohttp.ClientError,
            asyncio.TimeoutError,
            OSError,
            UnicodeError,  # a proxy password that is not Latin-1
        ) as exc:
            raise NetworkTransportError("web request failed") from exc

    async def get_json(
        self,
        url: str,
        *,
        params: Mapping[str, str | int] | None = None,
        headers: Mapping[str, str] | None = None,
        allowed_domains: tuple[str, ...] = (),
        blocked_domains: tuple[str, ...] = (),
    ) -> Any:
        response = await self.get(
            url,
            params=params,
            headers=headers,
            accepted_content_types=("application/json",),
            allowed_domains=allowed_domains,
            blocked_domains=blocked_domains,
        )
        return response.json()

    async def _request_with_redirects(
        self,
        session: aiohttp.ClientSession,
        url: str,
        *,
        params: Mapping[str, str | int] | None,
        headers: Mapping[str, str],
        allowed_domains: tuple[str, ...],
        blocked_domains: tuple[str, ...],
    ) -> aiohttp.ClientResponse:
        current_url = url
        current_headers = dict(headers)
        current_params = params
        for redirect_count in range(self.policy.max_redirects + 1):
            response = await session.request(
                "GET",
                current_url,
                params=current_params,
                headers=current_headers,
                allow_redirects=False,
                proxy=await public_proxy(current_url),
            )
            current_params = None
            if response.status not in _REDIRECT_STATUSES:
                return response
            location = response.headers.get("Location")
            response.release()
            if not location:
                raise SafeHttpError("redirect response has no Location header")
            if redirect_count == self.policy.max_redirects:
                raise SafeHttpError("URL exceeded the redirect limit")
            next_url = validate_public_url(
                urljoin(current_url, location),
                allowed_ports=self.policy.allowed_ports,
                allowed_domains=allowed_domains,
                blocked_domains=blocked_domains,
                max_url_characters=self.policy.max_url_characters,
            )
            if (
                not self.policy.allow_https_downgrade
                and urlsplit(current_url).scheme.lower() == "https"
                and urlsplit(next_url).scheme.lower() == "http"
            ):
                raise UnsafeUrlError("HTTPS redirects may not downgrade to HTTP")
            current_headers = _headers_after_redirect(
                current_headers, current_url, next_url
            )
            current_url = next_url
        raise AssertionError("unreachable redirect loop")


__all__ = [
    "DEFAULT_MAX_URL_CHARACTERS",
    "HttpStatusError",
    "NetworkTransportError",
    "PublicResolver",
    "ResponseTooLargeError",
    "SafeHttpClient",
    "SafeHttpError",
    "SafeHttpPolicy",
    "SafeHttpResponse",
    "UnexpectedContentTypeError",
    "UnsafeUrlError",
    "is_domain_allowed",
    "is_public_ip",
    "public_proxy",
    "url_address",
    "user_proxy",
    "validate_public_url",
]
