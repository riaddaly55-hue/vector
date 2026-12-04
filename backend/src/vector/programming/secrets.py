"""Keep secrets found in project files out of every output.

Source text is analysed in memory, but anything that leaves the engine (snippets, evidence,
reports, memory, patches) passes through ``clean``: known token formats are replaced
(``vector.kernel.redaction``) and so are literal values assigned to sensitive-looking keys
(``password = "..."``, ``"api_key": "..."``, ``TOKEN=...``). ``scan`` reports *where* a
hard-coded secret appears, never its value.
"""

from __future__ import annotations

import re

from vector.kernel.redaction import REDACTED, redact_text
from vector.programming.model import Issue, Loc

_WORD = (
    r"(?:password|passwd|passphrase|secret|token|api[_-]?key|apikey|access[_-]?key|"
    r"private[_-]?key|credentials?|client[_-]?secret|auth[_-]?token|bearer)"
)
# a key that *ends* in a sensitive word, then = or :, then a quoted literal without spaces
_QUOTED = re.compile(
    rf"""(?ix)(?P<key>["']?\b[\w.-]*{_WORD}["']?)(?P<sep>\s*(?:=|:)\s*)"""
    rf"""(?P<val>"[^"\s]{{8,}}"|'[^'\s]{{8,}}')"""
)
# unquoted values only count in YAML / INI / env-style files
_BARE = re.compile(
    rf"""(?ix)^\s*(?:export\s+)?(?P<key>[\w.-]*{_WORD})(?P<sep>\s*(?:=|:)\s*)"""
    rf"""(?P<val>[^\s"'#]{{8,}})\s*$"""
)
_BARE_SUFFIXES = (".yaml", ".yml", ".ini", ".cfg", ".env", ".properties", ".conf", ".example")
# values that are clearly not secrets: environment references, placeholders, type names
_BENIGN = re.compile(
    r"""(?ix)^["']?(
      \$\{?[\w.]+\}?|%\([\w]+\)s|<[^>]+>|\{\{[^}]+\}\}|
      (?:os\.)?(?:environ|getenv)\b.*|process\.env\..*|settings\..*|config\..*|
      none|null|true|false|changeme|example|placeholder|xxx+|\*+|redacted|\[redacted\]|
      your[_-].*|dummy.*|test[_-]?(?:token|secret|key|password).*|fake.*|\w+\(.*|
      [a-z_]+|[A-Z_]+
    )["']?$"""
)


def _is_secret_value(val: str) -> bool:
    v = val.strip()
    return not _BENIGN.match(v) and REDACTED not in v


def _patterns(path: str) -> tuple[re.Pattern[str], ...]:
    return (_QUOTED, _BARE) if path.lower().endswith(_BARE_SUFFIXES) else (_QUOTED,)


def clean(text: str, path: str = "") -> str:
    """Redact known token formats and literal values of sensitive keys."""
    text = redact_text(text)

    def sub(m: re.Match[str]) -> str:
        if not _is_secret_value(m.group("val")):
            return m.group(0)
        q = m.group("val")[0] if m.group("val")[0] in "\"'" else ""
        return f"{m.group('key')}{m.group('sep')}{q}{REDACTED}{q}"

    text = _QUOTED.sub(sub, text)
    if path.lower().endswith(_BARE_SUFFIXES) or not path:
        text = "\n".join(_BARE.sub(sub, line) for line in text.split("\n"))
    return text


def scan(path: str, text: str, *, max_issues: int = 20, test: bool = False) -> list[Issue]:
    """Locations of probable hard-coded secrets (value never included)."""
    out: list[Issue] = []
    pats = _patterns(path)
    if (
        redact_text(text) == text
        and not any(_is_secret_value(m.group("val")) for pat in pats for m in pat.finditer(text))
        and (len(pats) == 1 or not any(_BARE.match(x) for x in text.splitlines()))
    ):
        return out  # nothing anywhere: skip the per-line pass
    for no, line in enumerate(text.splitlines(), 1):
        if len(out) >= max_issues:
            break
        stripped = line.strip()
        if stripped.startswith(("#", "//")) and "=" not in stripped and ":" not in stripped:
            continue
        hit = redact_text(line) != line
        if not hit:
            for pat in pats:
                if any(_is_secret_value(m.group("val")) for m in pat.finditer(line)):
                    hit = True
                    break
        if hit:
            out.append(
                Issue(
                    rule="SEC001",
                    severity="info" if test else "warning",
                    category="security",
                    message="possible hard-coded secret (value withheld)"
                    + (
                        "; in a test file, probably a fixture"
                        if test
                        else "; keep credentials in the environment or a secret store"
                    ),
                    loc=Loc(path=path, line=no),
                    snippet=clean(line.strip(), path)[:200],
                    basis="text_rule",
                )
            )
    return out
