"""Host-name canonicalisation shared by settings validation and the web tools."""

from __future__ import annotations

import re

_LDH_HOST = re.compile(
    r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+"
)


def canonical_host(name: str) -> str | None:
    """Canonical form of a DNS host name for exact matching: lower case, no trailing dot,
    ASCII letters/digits/hyphens only, at least two labels, a non-numeric last label. Anything
    else (IP addresses in any notation, IDN, percent-encoding, brackets, wildcards) is None."""
    if not name.isascii():  # before lower(): e.g. KELVIN SIGN lower-cases to ASCII "k"
        return None
    host = name.lower()
    if host.endswith("."):
        host = host[:-1]
    if not _LDH_HOST.fullmatch(host) or len(host) > 253:
        return None
    if re.fullmatch(r"[0-9]+|0x[0-9a-f]*", host.rsplit(".", 1)[-1]):
        return None
    return host
