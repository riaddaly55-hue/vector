"""Reads one PDF in a process of its own (started by ``papers.reader``): with PDFium, or with the
reader of our own when a module is named.

PDFium is native code and the files come from the web, so this process gives up what it does not
need before it looks at the document: network (an empty network namespace), files (Landlock: none
can be opened, changed or removed), root, further processes, most memory and time. What the
system does not offer is left out; ``confine`` returns what holds. It prints one JSON object. Run
with ``python -I``."""

from __future__ import annotations

import codecs
import contextlib
import ctypes
import importlib
import json
import os
import sys

NOBODY = 65534
OWN = 2_000_000_000  # plus the process id: a user nothing else on the system has


def _landlock(libc: ctypes.CDLL) -> bool:
    """No file can be opened, written, truncated or removed from now on (Linux 5.13 on)."""
    create, restrict = 444, 446  # the same numbers on every architecture
    abi = libc.syscall(create, None, ctypes.c_size_t(0), 1)
    if abi < 1:
        return False
    files = (1 << {1: 13, 2: 14}.get(abi, 15)) - 1
    # from version 6 on also: no signals to other processes, no abstract sockets
    rights = (ctypes.c_uint64 * 3)(files, 0, 3 if abi >= 6 else 0)
    size = 24 if abi >= 6 else 8
    rules = libc.syscall(create, ctypes.byref(rights), ctypes.c_size_t(size), 0)
    if rules < 0:
        return False
    done = libc.syscall(restrict, rules, 0) == 0
    os.close(rules)
    return bool(done)


def confine(cpu_s: int, memory_mb: int) -> dict[str, bool]:
    holds = dict.fromkeys(("network", "files", "user", "limits"), False)
    try:
        import resource
    except ImportError:  # not a POSIX system: the caller's time limit remains
        return holds
    root = os.geteuid() == 0
    with contextlib.suppress(OSError, AttributeError):
        os.unshare(os.CLONE_NEWNET if root else os.CLONE_NEWUSER | os.CLONE_NEWNET)
        holds["network"] = True
    if root:
        # a user of its own for every worker: none can disturb another one
        for who in (OWN + os.getpid(), NOBODY):
            with contextlib.suppress(OSError):
                os.setgroups([])
                os.setgid(who)
                os.setuid(who)
                break
    holds["user"] = os.geteuid() != 0
    if sys.platform == "linux":
        libc = ctypes.CDLL(None, use_errno=True)
        libc.prctl(38, 1, 0, 0, 0)  # PR_SET_NO_NEW_PRIVS
        holds["files"] = _landlock(libc)
    holds["limits"] = True
    for what, most in (
        (resource.RLIMIT_CPU, cpu_s),
        (resource.RLIMIT_AS, memory_mb * 1_048_576),
        (resource.RLIMIT_FSIZE, 0),
        (resource.RLIMIT_CORE, 0),
        (resource.RLIMIT_NPROC, 0),
    ):
        try:
            resource.setrlimit(what, (most, most))
        except (OSError, ValueError):
            holds["limits"] = False
    return holds


def no_more(event: str, _args: object) -> None:
    if event.startswith(("socket.", "subprocess.", "os.exec", "os.fork", "os.posix_spawn")):
        raise RuntimeError("not allowed here")


def read(data: bytes, most_pages: int, most_chars: int) -> dict[str, object]:
    import pypdfium2 as pdfium

    try:
        doc = pdfium.PdfDocument(data)
    except pdfium.PdfiumError as exc:
        return {"error": "encrypted" if "assword" in str(exc) else "malformed"}
    pages: list[str] = []
    images: list[int] = []
    total = 0
    count = len(doc)
    for n in range(min(count, most_pages)):
        try:
            page = doc[n]
            text = page.get_textpage().get_text_range()
        except pdfium.PdfiumError:
            text = ""
        pages.append(text)
        if len(text.strip()) < 20:
            images.append(n + 1)
        total += len(text)
        if total > most_chars:
            break
    try:
        meta = {k: v for k, v in doc.get_metadata_dict().items() if v}
    except pdfium.PdfiumError:
        meta = {}
    return {"count": count, "pages": pages, "bare": images, "metadata": meta}


def plain(module: object, data: bytes, most: list[int], most_chars: int) -> dict[str, object]:
    try:
        got: dict[str, object] = module.extract(  # type: ignore[attr-defined]
            data, max_inflate=most[0], max_streams=most[1]
        )
    except Exception as exc:
        code = getattr(exc, "code", "malformed_document")
        return {"refused": [str(code), str(exc)[:300] or type(exc).__name__]}
    text = str(got.get("text", ""))
    if len(text) > most_chars:
        warnings = got.get("warnings")
        got = {**got, "text": text[:most_chars], "status": "partial", "warnings": [
            *(warnings if isinstance(warnings, list) else []),
            f"only the first {most_chars} characters were read"]}  # fmt: skip
    return got


def main() -> None:
    most_pages, most_chars, cpu_s, memory_mb = (int(x) for x in sys.argv[1:5])
    data = sys.stdin.buffer.read()
    # loaded before the limits: afterwards no file can be opened
    own = importlib.import_module(sys.argv[5]) if len(sys.argv) > 5 else None
    if own is None:
        importlib.import_module("pypdfium2")
    for name in ("cp1252", "latin-1", "ascii", "utf-8", "utf-16", "utf-16-be", "utf-16-le"):
        codecs.lookup(name)
    holds = confine(cpu_s, memory_mb)
    sys.addaudithook(no_more)
    try:
        if own is not None:
            out = plain(own, data, [int(x) for x in sys.argv[6:8]], most_chars)
        else:
            out = read(data, most_pages, most_chars)
    except MemoryError:
        out = {"error": "memory"} if own is None else {
            "refused": ["malformed_document", "the PDF needs too much memory"]}  # fmt: skip
    out["open"] = sorted(k for k, v in holds.items() if not v)
    sys.stdout.write(json.dumps(out))


if __name__ == "__main__":
    main()
