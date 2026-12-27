"""Reads one PDF with PDFium in a process of its own (started by ``papers.reader``).

PDFium is native code and the files come from the web, so this process gets nothing: the document
on standard input, no environment, no files to write, no further processes, little memory and
time. It prints one JSON object with the text of every page. Run with ``python -I``."""

from __future__ import annotations

import contextlib
import json
import sys


def confine(cpu_s: int, memory_mb: int) -> None:
    try:
        import resource
    except ImportError:  # not a POSIX system: the caller's time limit remains
        return
    for what, most in (
        (resource.RLIMIT_CPU, cpu_s),
        (resource.RLIMIT_AS, memory_mb * 1_048_576),
        (resource.RLIMIT_FSIZE, 0),
        (resource.RLIMIT_CORE, 0),
        (resource.RLIMIT_NPROC, 0),
    ):
        with contextlib.suppress(OSError, ValueError):
            resource.setrlimit(what, (most, most))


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


def main() -> None:
    most_pages, most_chars, cpu_s, memory_mb = (int(x) for x in sys.argv[1:5])
    data = sys.stdin.buffer.read()
    import pypdfium2  # noqa: F401  # loaded before the limits: it opens its library

    confine(cpu_s, memory_mb)
    sys.addaudithook(no_more)
    try:
        out = read(data, most_pages, most_chars)
    except MemoryError:
        out = {"error": "memory"}
    sys.stdout.write(json.dumps(out))


if __name__ == "__main__":
    main()
