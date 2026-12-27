"""Text of a PDF through PDFium (optional extra ``documents``), read in a confined process.

PDFium reads real papers far better than the reader of our own in ``tools.pdf`` (spaces, ligatures,
columns, two-byte fonts). ``read`` returns ``None`` when it is not installed or did not succeed;
the caller then uses our own reader, and the result says which one was used."""

from __future__ import annotations

import importlib.util
import json
import logging
import re
import subprocess  # nosec B404
import sys
import unicodedata
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

MOST_PAGES, MOST_CHARS = 1500, 6_000_000
TIME_S, CPU_S, MEMORY_MB = 40.0, 30, 2048
WORKER = Path(__file__).with_name("worker.py")
_LIGATURES = {ord(k): unicodedata.normalize("NFKC", k) for k in "ﬀﬁﬂﬃﬄﬅﬆ"}
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffe\uffff\ud800-\udfff]")


def available() -> bool:
    return importlib.util.find_spec("pypdfium2") is not None


def clean(text: str) -> str:
    """Line ends as elsewhere, and a hyphen at a line's end as a hyphen (PDFium marks it)."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\ufffe", "-\n")
    return re.sub(r"\n{3,}", "\n\n", _CONTROL.sub("", text.translate(_LIGATURES))).strip()


def _work(data: bytes, *more: str) -> dict[str, Any]:
    """One document through the confined process; empty when it failed or took too much."""
    try:
        done = subprocess.run(  # noqa: S603  # nosec B603  # our own file, no shell
            [sys.executable, "-I", str(WORKER), str(MOST_PAGES), str(MOST_CHARS), str(CPU_S),
             str(MEMORY_MB), *more],
            input=data, capture_output=True, timeout=TIME_S, env={}, cwd="/", check=False,
        )  # fmt: skip
        got = json.loads(done.stdout) if done.returncode == 0 else {}
    except (OSError, subprocess.SubprocessError, ValueError):
        return {}
    if not isinstance(got, dict):
        return {}
    if missing := got.pop("open", None):
        log.warning("the PDF reader runs without its confinement of %s", ", ".join(missing))
    return got


def plain(data: bytes, module: str, max_inflate: int, max_streams: int) -> dict[str, Any]:
    """The document through ``extract`` of our own reader, in the same confined process.
    ``refused``: code and message, when it cannot be read."""
    got = _work(data, module, str(max_inflate), str(max_streams))
    return got or {"refused": ["malformed_document", "the PDF cannot be read within the limits "
                               "of time and memory"]}  # fmt: skip


def read(data: bytes) -> dict[str, Any] | None:
    """The document as ``tools.pdf.extract`` returns it, or ``None``."""
    if not available():
        return None
    got = _work(data)
    if not isinstance(got.get("pages"), list):
        return None
    pages = [clean(str(p)) for p in got["pages"]]
    if not any(pages):
        return None
    sections, offsets, pos = [], [], 0
    for n, text in enumerate(pages, start=1):
        offsets.append([n, pos])
        sections.append({"title": f"Page {n}", "level": 1, "offset": pos, "page": n})
        pos += len(text) + 2
    warnings = []
    bare = [int(n) for n in got.get("bare", [])]
    if bare:
        warnings.append(
            f"hardly any text on page(s) {', '.join(map(str, bare[:20]))}: pictures are not read"
        )
    if len(pages) < int(got["count"]):
        warnings.append(f"only the first {len(pages)} of {got['count']} pages were read")
    meta = {str(k).lower(): str(v)[:300] for k, v in (got.get("metadata") or {}).items()}
    return {
        "text": "\n\n".join(pages),
        "sections": sections,
        "metadata": {"pages": int(got["count"]), **meta, "reader": "pdfium",
                     "page_offsets": offsets},
        "status": "partial" if warnings else "complete",
        "warnings": [*warnings, "figures are not read, and tables lose their columns"],
    }  # fmt: skip
