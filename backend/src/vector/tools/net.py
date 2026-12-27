"""Outbound HTTP for web tools, with SSRF protection (stdlib only, no new dependency).

* URLs: http(s) only, no embedded credentials, ports 80/443 unless the owner allowed the host;
  HTTPS required by default.
* Every hostname is resolved once; **all** addresses must be public (not loopback, private,
  link-local, CGNAT, multicast, reserved, unspecified, IPv4-mapped private). The connection
  is then made to the validated address itself (TLS still verifies the hostname via SNI),
  so a second DNS answer cannot redirect it (DNS rebinding).
* Redirects are followed manually (at most 5), each target validated the same way.
* Size, time and content-type limits; ``Accept-Encoding: identity`` (compressed bodies are
  refused rather than inflated without bounds).

Optional proxy (Day 12.5, ``tools/proxy.py``): when the owner configures one, requests go
through an HTTP ``CONNECT`` tunnel with end-to-end TLS. All checks above still run on every
hop; destinations with non-public addresses (owner-allowed hosts only) never use the proxy.
Without a proxy configuration the client connects directly, as before.
"""

from __future__ import annotations

import contextlib
import http.client
import ipaddress
import re
import socket
import ssl
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from urllib.parse import urljoin, urlsplit

from vector.kernel.hosts import canonical_host
from vector.tools.models import ToolError
from vector.tools.proxy import ProxyConfig, open_tunnel

Resolver = Callable[[str, int], list[str]]
TEXT_TYPES = frozenset(
    {
        "text/html",
        "application/xhtml+xml",
        "text/plain",
        "text/markdown",
        "text/csv",
        "application/json",
        "application/xml",
        "text/xml",
    }
)
DOC_TYPES = frozenset(
    {"application/pdf", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
)
USER_AGENT = "VECTOR-tools/0.1 (+local assistant; robots respected by the user)"


def default_resolver(host: str, port: int) -> list[str]:
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return sorted({str(i[4][0]) for i in infos})


@dataclass(frozen=True)
class NetPolicy:
    require_https: bool = True
    allow_private: bool = False  # never true outside tests
    allowed_hosts: frozenset[str] = frozenset()  # owner-configured exceptions (e.g. SearXNG)
    allow_any_port: bool = False
    max_bytes: int = 2_000_000
    max_document_bytes: int = 48 * 1_048_576  # documents (PDF/DOCX) fetched by URL
    document_timeout_s: float = 90.0
    timeout_s: float = 15.0
    max_redirects: int = 5
    # Strict destination allowlist (exact, canonical host names). When set, every URL and
    # redirect hop must be https://<listed host> on port 443, and nothing else is contacted:
    # not the owner exceptions in allowed_hosts, not IP literals, not other ports.
    only_hosts: frozenset[str] | None = None


def is_public(ip: str) -> bool:
    addr = ipaddress.ip_address(ip.split("%", 1)[0])
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    return bool(
        addr.is_global
        and not addr.is_multicast
        and not addr.is_reserved
        and not addr.is_loopback
        and not addr.is_link_local
        and not addr.is_private
        and not addr.is_unspecified
    )


@dataclass
class Target:
    url: str
    scheme: str
    host: str
    port: int
    path: str
    addresses: list[str]  # empty only when the proxy resolves names (remote_dns)


@dataclass
class Fetched:
    url: str
    final_url: str
    status: int
    content_type: str
    charset: str | None
    body: bytes
    truncated: bool
    retrieved_at: datetime
    redirects: list[str] = field(default_factory=list)
    address: str = ""
    elapsed_ms: int = 0
    via_proxy: bool = False

    def text(self) -> str:
        try:
            return self.body.decode(self.charset or "utf-8", errors="replace")
        except LookupError:
            return self.body.decode("utf-8", errors="replace")


class WebClient:
    def __init__(
        self,
        policy: NetPolicy | None = None,
        resolver: Resolver | None = None,
        tls: ssl.SSLContext | None = None,
        proxy: ProxyConfig | None = None,
    ) -> None:
        self.policy = policy or NetPolicy()
        self.resolver = resolver or default_resolver
        self.tls = tls or ssl.create_default_context()
        self.proxy = proxy

    # ---- validation ------------------------------------------------------------------------

    def validate(self, url: str) -> Target:
        p = self.policy
        if len(url) > 2048:
            raise ToolError("invalid_url", "URL is too long")
        parts = urlsplit(url.strip())
        scheme = parts.scheme.lower()
        if scheme not in ("http", "https"):
            raise ToolError("invalid_url", "only http(s) URLs are allowed")
        if parts.username or parts.password:
            raise ToolError("invalid_url", "URLs with embedded credentials are refused")
        host = (parts.hostname or "").rstrip(".").lower()
        if not host:
            raise ToolError("invalid_url", "the URL has no host")
        try:
            host.encode("idna")
            port = parts.port or (443 if scheme == "https" else 80)
        except (UnicodeError, ValueError) as exc:
            raise ToolError("invalid_url", "the URL host or port is invalid") from exc
        if p.only_hosts is not None:
            self._check_only_hosts(parts.hostname or "", scheme, parts.port)
            allowed_host = False  # owner exceptions never widen the strict list
        else:
            allowed_host = host in p.allowed_hosts
        if scheme == "http" and p.require_https and not allowed_host:
            raise ToolError("https_required", "only HTTPS URLs are allowed")
        if port not in (80, 443) and not (p.allow_any_port or allowed_host):
            raise ToolError("port_not_allowed", f"port {port} is not allowed")
        try:
            literal = ipaddress.ip_address(host.strip("[]"))
            addresses = [str(literal)]
        except ValueError:
            addresses = self._resolve(host, port, allowed_host)
        if not (p.allow_private or allowed_host):
            bad = [a for a in addresses if not is_public(a)]
            if bad:
                raise ToolError(
                    "blocked_address",
                    "the host resolves to a loopback, private, link-local or reserved address",
                    addresses=bad[:4],
                )
        path = parts.path or "/"
        if parts.query:
            path += "?" + parts.query
        return Target(url=url, scheme=scheme, host=host, port=port, path=path, addresses=addresses)

    def permits(self, url: str) -> bool:
        """Whether the strict host allowlist (if any) admits this URL. No DNS, no network;
        ``fetch`` still validates everything. Lets callers skip destinations up front."""
        if self.policy.only_hosts is None:
            return True
        parts = urlsplit(url.strip())
        try:
            self._check_only_hosts(parts.hostname or "", parts.scheme.lower(), parts.port)
        except (ToolError, ValueError):
            return False
        return not (parts.username or parts.password)

    def _check_only_hosts(self, raw_host: str, scheme: str, port: int | None) -> None:
        only = self.policy.only_hosts or frozenset()
        host = canonical_host(raw_host)
        if host is None or host not in only:
            raise ToolError(
                "host_not_allowed", "this destination is not in the strict host allowlist"
            )
        if scheme != "https":
            raise ToolError("https_required", "the strict host allowlist requires HTTPS")
        if port not in (None, 443):
            raise ToolError("port_not_allowed", f"port {port} is not allowed")

    # ---- fetching (blocking; run in a thread) ----------------------------------------------

    def _resolve(self, host: str, port: int, allowed_host: bool) -> list[str]:
        p = self.policy
        internal = host == "localhost" or host.endswith((".localhost", ".local", ".internal"))
        if internal and not (p.allow_private or allowed_host):
            raise ToolError("blocked_address", "internal host names are blocked")
        # Numeric or hex host names (2130706433, 0x7f.1, 127.1) are IP addresses in disguise
        # for many resolvers and proxies; no real top-level domain is numeric.
        last = host.rsplit(".", 1)[-1]
        if re.fullmatch(r"[0-9]+|0x[0-9a-f]*", last) and not allowed_host:
            raise ToolError("blocked_address", "numeric host names are blocked")
        try:
            addresses = self.resolver(host, port)
        except OSError as exc:
            if not self._proxy_resolves(host):
                raise ToolError("dns_failure", f"could not resolve {host}") from exc
            return []  # the trusted proxy resolves it (documented assumption)
        if not addresses and not self._proxy_resolves(host):
            raise ToolError("dns_failure", f"no address for {host}")
        return addresses

    def _proxy_resolves(self, host: str) -> bool:
        return bool(self.proxy and self.proxy.remote_dns and not self.proxy.bypass(host))

    def route(self, t: Target) -> str:
        """``direct`` or ``proxy``. Non-public destinations (owner-allowed hosts only) and
        ``NO_PROXY`` hosts are never sent through the proxy."""
        if self.proxy is None or self.proxy.bypass(t.host):
            return "direct"
        if t.addresses and not all(is_public(a) for a in t.addresses):
            return "direct"
        return "proxy"

    def _connection(self, t: Target, timeout: float) -> http.client.HTTPConnection:
        if self.route(t) == "proxy":
            assert self.proxy is not None
            via = t.addresses[0] if (self.proxy.connect_by_address and t.addresses) else t.host
            if t.scheme == "https":
                return _TunnelHTTPS(t.host, t.port, timeout, self.tls, self.proxy, via)
            return _TunnelHTTP(t.host, t.port, timeout, self.proxy, via)
        ip = t.addresses[0]
        if t.scheme == "https":
            return _PinnedHTTPS(t.host, ip, t.port, timeout, self.tls)
        return _PinnedHTTP(t.host, ip, t.port, timeout)

    def fetch(
        self, url: str, *, accept: frozenset[str] = TEXT_TYPES, max_bytes: int | None = None
    ) -> Fetched:
        p = self.policy
        ceiling = p.max_document_bytes if accept & DOC_TYPES else p.max_bytes
        limit = min(max_bytes or p.max_bytes, ceiling)
        start = time.monotonic()
        deadline = start + (p.document_timeout_s if accept & DOC_TYPES else p.timeout_s)
        redirects: list[str] = []
        current = url
        for _ in range(p.max_redirects + 1):
            t = self.validate(current)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ToolError("timeout", "the request timed out")
            conn = self._connection(t, min(remaining, p.timeout_s))
            # headers or a body that come drop by drop keep every single read alive: at the
            # deadline the connection is cut from outside
            done = threading.Event()
            threading.Thread(target=_cut, args=(conn, remaining, done), daemon=True).start()
            try:
                conn.connect()
                if time.monotonic() >= deadline:
                    raise ToolError("timeout", "the request timed out")
                conn.request(
                    "GET",
                    t.path,
                    headers={
                        "User-Agent": USER_AGENT,
                        "Accept": ", ".join(sorted(accept)),
                        "Accept-Encoding": "identity",
                        "Connection": "close",
                    },
                )
                resp = conn.getresponse()
                if time.monotonic() >= deadline:
                    raise ToolError("timeout", "the request timed out")
                if resp.status in (301, 302, 303, 307, 308):
                    loc = resp.getheader("Location")
                    if not loc:
                        raise ToolError("malformed_response", "redirect without a location")
                    redirects.append(current)
                    current = urljoin(current, loc)
                    continue
                if resp.status >= 400:
                    raise ToolError(
                        "http_error",
                        f"the site answered HTTP {resp.status}",
                        http_status=resp.status,
                    )
                if resp.status != 200:
                    raise ToolError("unsupported_status", f"unexpected HTTP {resp.status}")
                enc = (resp.getheader("Content-Encoding") or "identity").lower()
                if enc not in ("identity", ""):
                    raise ToolError("unsupported_encoding", f"content encoding {enc} refused")
                ctype_raw = resp.getheader("Content-Type") or ""
                ctype = ctype_raw.split(";", 1)[0].strip().lower()
                if ctype not in accept:
                    raise ToolError(
                        "unsupported_content_type",
                        f"content type {ctype or 'missing'} is not supported",
                    )
                charset = None
                for part in ctype_raw.split(";")[1:]:
                    k, _, v = part.strip().partition("=")
                    if k.lower() == "charset":
                        charset = v.strip('"').lower() or None
                declared = resp.getheader("Content-Length")
                if declared and declared.isdigit() and int(declared) > limit * 4:
                    raise ToolError("response_too_large", "the response is too large")
                body = b""
                while len(body) <= limit:
                    if time.monotonic() > deadline:
                        raise ToolError("timeout", "the request timed out")
                    piece = resp.read1(min(262_144, limit + 1 - len(body)))
                    if not piece:
                        break
                    body += piece
                if time.monotonic() >= deadline and len(body) <= limit:
                    raise ToolError("timeout", "the request timed out")
                truncated = len(body) > limit
                return Fetched(
                    url=url,
                    final_url=current,
                    status=resp.status,
                    content_type=ctype,
                    charset=charset,
                    body=body[:limit],
                    truncated=truncated,
                    retrieved_at=datetime.now(UTC),
                    redirects=redirects,
                    address=t.addresses[0] if t.addresses else "",
                    elapsed_ms=int((time.monotonic() - start) * 1000),
                    via_proxy=isinstance(conn, (_TunnelHTTP, _TunnelHTTPS)),
                )
            except TimeoutError as exc:
                raise ToolError("timeout", "the request timed out") from exc
            except ssl.SSLError as exc:
                if time.monotonic() >= deadline:
                    raise ToolError("timeout", "the request timed out") from exc
                raise ToolError("tls_error", f"TLS failure: {exc.reason}") from exc
            except (http.client.HTTPException, ValueError) as exc:
                if time.monotonic() >= deadline:
                    raise ToolError("timeout", "the request timed out") from exc
                raise ToolError(
                    "malformed_response", f"invalid HTTP response: {type(exc).__name__}"
                ) from exc
            except ConnectionError as exc:
                if time.monotonic() >= deadline:
                    raise ToolError("timeout", "the request timed out") from exc
                raise ToolError("unreachable", "the site could not be reached") from exc
            except OSError as exc:
                if time.monotonic() >= deadline:
                    raise ToolError("timeout", "the request timed out") from exc
                raise ToolError("unreachable", f"network error: {exc.strerror or exc}") from exc
            finally:
                done.set()
                conn.close()
        raise ToolError("too_many_redirects", f"more than {p.max_redirects} redirects")


def _cut(conn: http.client.HTTPConnection, after: float, done: threading.Event) -> None:
    """Cuts the connection at the deadline, and again until the request has ended: at the first
    time it may not have a socket yet."""
    if done.wait(after):
        return
    while True:
        sock = conn.sock
        if sock is not None:
            with contextlib.suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)
        if done.wait(0.1):
            return


def _tls(conn: http.client.HTTPSConnection, ctx: ssl.SSLContext, sock: socket.socket) -> None:
    """The handshake with the socket already known to the connection, so that it can be cut."""
    conn.sock = tls = ctx.wrap_socket(
        sock, server_hostname=conn.host, do_handshake_on_connect=False
    )
    try:
        tls.do_handshake()
    except AttributeError as exc:  # cut at the deadline before the handshake began
        raise ConnectionResetError("cut off") from exc


class _PinnedHTTP(http.client.HTTPConnection):
    def __init__(self, host: str, ip: str, port: int, timeout: float) -> None:
        super().__init__(host, port, timeout=timeout)
        self._ip = ip

    def connect(self) -> None:
        self.sock = socket.create_connection((self._ip, self.port), self.timeout)


class _PinnedHTTPS(http.client.HTTPSConnection):
    def __init__(self, host: str, ip: str, port: int, timeout: float, ctx: ssl.SSLContext) -> None:
        super().__init__(host, port, timeout=timeout, context=ctx)
        self._ip = ip
        self._ctx = ctx

    def connect(self) -> None:
        sock = socket.create_connection((self._ip, self.port), self.timeout)
        _tls(self, self._ctx, sock)


class _TunnelHTTP(http.client.HTTPConnection):
    """Plain HTTP through a CONNECT tunnel (the request still uses origin form)."""

    def __init__(self, host: str, port: int, timeout: float, proxy: ProxyConfig, via: str) -> None:
        super().__init__(host, port, timeout=timeout)
        self._proxy, self._via = proxy, via

    def connect(self) -> None:
        self.sock = open_tunnel(self._proxy, self._via, self.port, float(self.timeout or 15))


class _TunnelHTTPS(http.client.HTTPSConnection):
    """HTTPS through a CONNECT tunnel; TLS is end-to-end with the destination host name."""

    def __init__(
        self,
        host: str,
        port: int,
        timeout: float,
        ctx: ssl.SSLContext,
        proxy: ProxyConfig,
        via: str,
    ) -> None:
        super().__init__(host, port, timeout=timeout, context=ctx)
        self._ctx, self._proxy, self._via = ctx, proxy, via

    def connect(self) -> None:
        sock = open_tunnel(self._proxy, self._via, self.port, float(self.timeout or 15))
        _tls(self, self._ctx, sock)
