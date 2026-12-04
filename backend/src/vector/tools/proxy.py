"""Optional HTTP proxy for the web tools: explicit configuration and CONNECT tunnelling.

Security model (see docs/tools.md, "Proxy"):

* The proxy is an owner-configured, **trusted** network component. It is off unless the owner
  sets ``web_proxy_url`` or explicitly opts in to the standard ``HTTPS_PROXY``/``NO_PROXY``
  environment variables (``web_proxy_from_env``). Nothing is picked up implicitly.
* Only ``http://host:port`` proxies are accepted. Every request goes through a ``CONNECT``
  tunnel, and HTTPS is negotiated end-to-end with the destination inside it (the certificate
  is checked against the destination host name). TLS *to* the proxy (``https://`` proxy URLs)
  is not supported in V0.
* Using a proxy does not make a request safe. Every URL and every redirect hop is still
  validated by ``WebClient.validate`` exactly as without a proxy (scheme, HTTPS, ports,
  embedded credentials, IP literals, internal names, and the resolved addresses when local
  DNS works). Destinations that resolve to non-public addresses (only possible for
  owner-allowed hosts) are never sent through the proxy.
* ``remote_dns``: when the machine cannot resolve names itself (common behind a proxy), the
  owner may let the proxy resolve them. The local checks on IP literals and internal names
  still apply, but the final address is chosen by the proxy, so the proxy must refuse private,
  loopback and metadata destinations itself. This is a documented assumption, off by default.
* Credentials (Basic auth) live only in this object; they are never part of a URL, a log
  line, an exception message, a repr or an API response. Messages built from proxy answers
  pass through ``redact``.
"""

from __future__ import annotations

import base64
import ipaddress
import socket
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from urllib.parse import unquote, urlsplit

from vector.tools.models import ToolError

MAX_CONNECT_RESPONSE = 16 * 1024


@dataclass(frozen=True)
class ProxyConfig:
    host: str
    port: int
    username: str | None = field(default=None, repr=False)
    password: str | None = field(default=None, repr=False)
    no_proxy: tuple[str, ...] = ()
    remote_dns: bool = False
    connect_by_address: bool = False  # CONNECT to the validated IP instead of the host name
    source: str = "explicit"

    def __repr__(self) -> str:
        auth = "yes" if self.username is not None else "no"
        return f"ProxyConfig({self.display}, auth={auth}, source={self.source})"

    __str__ = __repr__

    @property
    def display(self) -> str:
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"http://{host}:{self.port}"

    def describe(self) -> dict[str, object]:
        """Safe summary for status endpoints and logs (never credentials)."""
        return {
            "proxy": self.display,
            "authentication": self.username is not None,
            "no_proxy_entries": len(self.no_proxy),
            "remote_dns": self.remote_dns,
            "connect_by_address": self.connect_by_address,
            "source": self.source,
        }

    def auth_header(self) -> str | None:
        if self.username is None:
            return None
        token = base64.b64encode(f"{self.username}:{self.password or ''}".encode()).decode()
        return f"Basic {token}"

    def redact(self, text: str) -> str:
        secrets = [s for s in (self.username, self.password) if s]
        header = self.auth_header()
        if header:
            secrets.append(header.split(" ", 1)[1])
        for s in sorted(secrets, key=len, reverse=True):
            text = text.replace(s, "***")
        return text

    def bypass(self, host: str) -> bool:
        """``NO_PROXY`` semantics: ``*``, exact host, domain suffix (``.example.org`` or
        ``example.org``), IP address or CIDR range."""
        host = host.strip("[]").lower().rstrip(".")
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            ip = None
        for raw in self.no_proxy:
            entry = raw.strip().lower().rstrip(".")
            if not entry:
                continue
            if entry == "*":
                return True
            if ip is not None:
                try:
                    if ip in ipaddress.ip_network(entry, strict=False):
                        return True
                except ValueError:
                    pass
                continue
            entry = entry.split(":", 1)[0] if entry.count(":") == 1 else entry
            bare = entry.lstrip(".")
            if host == bare or host.endswith("." + bare):
                return True
        return False


def parse_proxy_url(
    url: str,
    *,
    username: str | None = None,
    password: str | None = None,
    no_proxy: tuple[str, ...] = (),
    remote_dns: bool = False,
    connect_by_address: bool = False,
    source: str = "explicit",
) -> ProxyConfig:
    """Validate a proxy URL. Credentials embedded in the URL are moved out of it; error
    messages never repeat the URL."""
    parts = urlsplit(url.strip())
    if parts.scheme.lower() != "http":
        raise ValueError(
            "the proxy URL must start with http:// (TLS to the proxy is not supported; HTTPS "
            "destinations are still encrypted end-to-end through a CONNECT tunnel)"
        )
    if parts.path not in ("", "/") or parts.query or parts.fragment:
        raise ValueError("the proxy URL must be http://host:port with no path or query")
    host = (parts.hostname or "").lower()
    if not host:
        raise ValueError("the proxy URL has no host")
    try:
        port = parts.port
    except ValueError as exc:
        raise ValueError("the proxy URL has an invalid port") from exc
    if port is None:
        raise ValueError("the proxy URL must include a port")
    if parts.username is not None:
        if username is not None:
            raise ValueError("proxy credentials are given twice (URL and settings)")
        username, password = unquote(parts.username), unquote(parts.password or "")
    if password and username is None:
        raise ValueError("a proxy password needs a user name")
    for value in (username, password):
        if value and any(c in value for c in "\r\n"):
            raise ValueError("proxy credentials contain a line break")
    return ProxyConfig(
        host=host,
        port=port,
        username=username,
        password=password,
        no_proxy=tuple(e.strip() for e in no_proxy if e.strip()),
        remote_dns=remote_dns,
        connect_by_address=connect_by_address,
        source=source,
    )


def from_environment(
    env: Mapping[str, str], *, remote_dns: bool = False, connect_by_address: bool = False
) -> ProxyConfig | None:
    """Standard variables, read only when the owner opted in: ``HTTPS_PROXY`` (or
    ``HTTP_PROXY``) and ``NO_PROXY``, upper or lower case."""

    def get(name: str) -> str:
        return env.get(name) or env.get(name.lower()) or ""

    url = get("HTTPS_PROXY") or get("HTTP_PROXY")
    if not url:
        return None
    return parse_proxy_url(
        url,
        no_proxy=tuple(get("NO_PROXY").split(",")),
        remote_dns=remote_dns,
        connect_by_address=connect_by_address,
        source="environment",
    )


def open_tunnel(proxy: ProxyConfig, target: str, port: int, timeout: float) -> socket.socket:
    """Connect to the proxy and open a ``CONNECT target:port`` tunnel. Returns the raw
    socket, positioned after the proxy's response headers."""
    deadline = time.monotonic() + timeout
    try:
        sock = socket.create_connection((proxy.host, proxy.port), timeout)
    except TimeoutError as exc:
        raise ToolError("proxy_timeout", f"the proxy {proxy.display} did not answer") from exc
    except OSError as exc:
        raise ToolError(
            "proxy_unreachable", f"the proxy {proxy.display} could not be reached"
        ) from exc
    try:
        authority = f"[{target}]:{port}" if ":" in target else f"{target}:{port}"
        lines = [
            f"CONNECT {authority} HTTP/1.1",
            f"Host: {authority}",
            "User-Agent: VECTOR-tools/0.1",
            "Proxy-Connection: keep-alive",
        ]
        header = proxy.auth_header()
        if header:
            lines.append(f"Proxy-Authorization: {header}")
        sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode("latin-1"))
        data = b""
        while b"\r\n\r\n" not in data:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError
            sock.settimeout(remaining)
            chunk = sock.recv(4096)
            if not chunk:
                raise ToolError("proxy_error", f"the proxy {proxy.display} closed the connection")
            data += chunk
            if len(data) > MAX_CONNECT_RESPONSE:
                raise ToolError("proxy_error", "the proxy response headers are too large")
        head, _, rest = data.partition(b"\r\n\r\n")
        if rest:
            raise ToolError("proxy_error", "the proxy sent data before the tunnel was open")
        status_line = head.split(b"\r\n", 1)[0].decode("latin-1", errors="replace")
        parts = status_line.split(" ", 2)
        if len(parts) < 2 or not parts[0].startswith("HTTP/1.") or not parts[1].isdigit():
            raise ToolError("proxy_error", "the proxy sent an invalid response")
        code = int(parts[1])
        reason = proxy.redact(
            "".join(c for c in (parts[2] if len(parts) > 2 else "")[:120] if c.isprintable())
        )
        if code == 407:
            raise ToolError(
                "proxy_auth_failed" if header else "proxy_auth_required",
                f"the proxy {proxy.display} refused the credentials"
                if header
                else f"the proxy {proxy.display} requires authentication",
                http_status=code,
            )
        if not 200 <= code < 300:
            raise ToolError(
                "proxy_refused",
                f"the proxy {proxy.display} refused the connection (HTTP {code} {reason})".strip(),
                http_status=code,
            )
        sock.settimeout(max(0.001, deadline - time.monotonic()))
        return sock
    except TimeoutError as exc:
        sock.close()
        raise ToolError("proxy_timeout", f"the proxy {proxy.display} timed out") from exc
    except ToolError:
        sock.close()
        raise
    except OSError as exc:
        sock.close()
        raise ToolError("proxy_error", f"connection to the proxy {proxy.display} failed") from exc
