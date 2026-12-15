"""Bounded PDF text extraction (standard library only).

What it does:

* parses indirect objects, including compressed object streams (``/ObjStm``); later
  definitions win (incremental updates);
* walks the page tree from the catalog (falls back to object order) and extracts text per
  page from its content streams, with inherited resources;
* decodes literal and hex strings, using each font's ``/ToUnicode`` CMap (``bfchar`` and
  ``bfrange``) when present, otherwise single-byte fonts as Windows-1252;
* records where every page starts in the text (``page_offsets``), so later stages can cite a
  page without guessing.

What it does not do: OCR, images, encrypted files, filters other than Flate, glyph-name
encodings (``/Differences``) or exact layout. Two-byte fonts without a ToUnicode map cannot
be decoded and are counted. Status is ``complete`` only when every page produced text and
nothing was skipped or undecodable; otherwise ``partial`` (or ``failed`` with no text).

Limits: total decompressed bytes, number of streams and objects are bounded; malformed input
fails with a structured error instead of an exception.
"""

from __future__ import annotations

import re
import zlib
from dataclasses import dataclass, field
from typing import Any

from vector.tools.models import ToolError

MAX_OBJECTS = 50_000
_WS = b" \t\r\n\x0c\x00"
_DELIM = b"()<>[]{}/%"
_NUM = re.compile(rb"[+-]?(?:\d+\.?\d*|\.\d+)")
_OBJ = re.compile(rb"(?<![0-9])(\d{1,7})\s+(\d{1,5})\s+obj\b")


@dataclass(frozen=True)
class Ref:
    num: int


@dataclass(frozen=True)
class Name:
    value: str


@dataclass(frozen=True)
class Op:
    value: str


@dataclass(frozen=True)
class PdfString:
    raw: bytes
    hex: bool


@dataclass
class Budget:
    max_inflate: int
    max_streams: int
    inflated: int = 0
    streams: int = 0
    warnings: list[str] = field(default_factory=list)

    def warn(self, text: str) -> None:
        if text not in self.warnings:
            self.warnings.append(text)


# ---- lexer / parser ---------------------------------------------------------------------


def _literal(data: bytes, i: int) -> tuple[bytes, int]:
    """``data[i]`` is ``(``; returns the unescaped bytes and the index after ``)``."""
    out = bytearray()
    depth = 1
    i += 1
    n = len(data)
    while i < n:
        c = data[i]
        if c == 0x5C:  # backslash
            if i + 1 >= n:
                break
            e = data[i + 1]
            mapping = {0x6E: 10, 0x72: 13, 0x74: 9, 0x62: 8, 0x66: 12}
            if e in mapping:
                out.append(mapping[e])
                i += 2
            elif 0x30 <= e <= 0x37:
                j = i + 1
                while j < min(i + 4, n) and 0x30 <= data[j] <= 0x37:
                    j += 1
                out.append(int(data[i + 1 : j], 8) & 0xFF)
                i = j
            elif e in (13, 10):  # line continuation
                i += 2
                if e == 13 and i < n and data[i] == 10:
                    i += 1
            else:
                out.append(e)
                i += 2
            continue
        if c == 0x28:
            depth += 1
        elif c == 0x29:
            depth -= 1
            if depth == 0:
                return bytes(out), i + 1
        out.append(c)
        i += 1
    raise ToolError("malformed_document", "unterminated string in PDF")


def tokens(data: bytes, start: int = 0, end: int | None = None) -> Any:
    """Yield (token, position_after). Tokens: numbers, Name, PdfString, Op, '[', ']', '<<', '>>'."""
    i, n = start, len(data) if end is None else end
    while i < n:
        c = data[i : i + 1]
        if c in (b" ", b"\t", b"\r", b"\n", b"\x0c", b"\x00"):
            i += 1
        elif c == b"%":
            j = data.find(b"\n", i)
            i = n if j < 0 or j > n else j + 1
        elif c == b"(":
            raw, i = _literal(data, i)
            yield PdfString(raw, False), i
        elif data.startswith(b"<<", i):
            i += 2
            yield "<<", i
        elif data.startswith(b">>", i):
            i += 2
            yield ">>", i
        elif c == b"<":
            j = data.find(b">", i)
            if j < 0:
                raise ToolError("malformed_document", "unterminated hex string in PDF")
            h = re.sub(rb"[^0-9A-Fa-f]", b"", data[i + 1 : j])
            if len(h) % 2:
                h += b"0"
            yield PdfString(bytes.fromhex(h.decode()), True), j + 1
            i = j + 1
        elif c in (b"[", b"]", b"{", b"}"):
            i += 1
            yield c.decode(), i
        elif c == b"/":
            j = i + 1
            while j < n and data[j : j + 1] not in _WS and data[j : j + 1] not in _DELIM:
                j += 1
            name = re.sub(
                rb"#([0-9A-Fa-f]{2})", lambda m: bytes([int(m.group(1), 16)]), data[i + 1 : j]
            )
            yield Name(name.decode("latin-1")), j
            i = j
        else:
            m = _NUM.match(data, i)
            if m and (m.end() >= n or data[m.end() : m.end() + 1] in _WS + _DELIM):
                text = m.group(0)
                yield (float(text) if b"." in text else int(text)), m.end()
                i = m.end()
                continue
            j = i + 1
            while j < n and data[j : j + 1] not in _WS and data[j : j + 1] not in _DELIM:
                j += 1
            yield Op(data[i:j].decode("latin-1")), j
            i = j


def parse_value(data: bytes, pos: int) -> tuple[Any, int]:
    """Parse one object starting at ``pos`` (dicts, arrays, refs, names, strings, numbers)."""
    stack: list[Any] = []
    containers: list[tuple[str, int]] = []  # kind, stack index where it started
    for tok, after in tokens(data, pos):
        if tok in ("<<", "["):
            containers.append((tok, len(stack)))
            continue
        if tok in (">>", "]"):
            if not containers:
                raise ToolError("malformed_document", "unbalanced PDF object")
            kind, at = containers.pop()
            items = stack[at:]
            del stack[at:]
            if kind == "<<":
                d: dict[str, Any] = {}
                for k in range(0, len(items) - 1, 2):
                    if isinstance(items[k], Name):
                        d[items[k].value] = items[k + 1]
                stack.append(d)
            else:
                stack.append(items)
        elif isinstance(tok, Op) and tok.value == "R" and len(stack) >= 2:
            gen, num = stack.pop(), stack.pop()
            stack.append(Ref(int(num)))
            del gen
        elif isinstance(tok, Op) and tok.value in ("true", "false", "null"):
            stack.append({"true": True, "false": False, "null": None}[tok.value])
        elif isinstance(tok, Op):
            if not containers:  # e.g. "stream" or "endobj" ends the object
                return (stack[0] if stack else None), after - len(tok.value)
            stack.append(tok)
        else:
            stack.append(tok)
        if not containers and stack and not isinstance(stack[-1], int | float):
            return stack[0] if len(stack) == 1 else stack[-1], after
    return (stack[0] if stack else None), len(data)


# ---- document ------------------------------------------------------------------------------


class Pdf:
    def __init__(self, data: bytes, budget: Budget) -> None:
        self.data = data
        self.budget = budget
        self.objects: dict[int, Any] = {}
        self.streams: dict[int, bytes] = {}
        self._scan()

    def _scan(self) -> None:
        count = 0
        for m in _OBJ.finditer(self.data):
            count += 1
            if count > MAX_OBJECTS:
                self.budget.warn(f"stopped after {MAX_OBJECTS} objects")
                break
            num = int(m.group(1))
            try:
                value, after = parse_value(self.data, m.end())
            except (ToolError, ValueError, IndexError, RecursionError):
                continue
            self.objects[num] = value
            rest = self.data[after : after + 20].lstrip()
            if isinstance(value, dict) and rest.startswith(b"stream"):
                s = self.data.find(b"stream", after) + 6
                if self.data[s : s + 2] == b"\r\n":
                    s += 2
                elif self.data[s : s + 1] in (b"\n", b"\r"):
                    s += 1
                e = self.data.find(b"endstream", s)
                if e < 0:
                    self.budget.warn("truncated stream")
                    continue
                length = value.get("Length")
                if isinstance(length, int) and 0 <= length <= e - s:
                    e = s + length
                self.streams[num] = self.data[s:e]
        for num, value in list(self.objects.items()):
            if isinstance(value, dict) and self.name(value.get("Type")) == "ObjStm":
                self._objstm(num, value)

    def _objstm(self, num: int, head: dict[str, Any]) -> None:
        raw = self.decode(num)
        if raw is None:
            return
        first, count = head.get("First"), head.get("N")
        if not isinstance(first, int) or not isinstance(count, int):
            return
        nums = [t for t, _ in tokens(raw, 0, first)][: count * 2]
        for k in range(0, len(nums) - 1, 2):
            obj_num, offset = nums[k], nums[k + 1]
            if not isinstance(obj_num, int) or not isinstance(offset, int):
                continue
            if obj_num in self.objects:
                continue
            try:
                self.objects[obj_num], _ = parse_value(raw, first + offset)
            except (ToolError, ValueError, IndexError, RecursionError):
                continue

    @staticmethod
    def name(v: Any) -> str | None:
        return v.value if isinstance(v, Name) else None

    def get(self, v: Any, depth: int = 0) -> Any:
        while isinstance(v, Ref) and depth < 32:
            v = self.objects.get(v.num)
            depth += 1
        return v

    def decode(self, num: int) -> bytes | None:
        raw = self.streams.get(num)
        head = self.objects.get(num)
        if raw is None or not isinstance(head, dict):
            return None
        b = self.budget
        b.streams += 1
        if b.streams > b.max_streams:
            b.warn(f"stopped after {b.max_streams} streams")
            return None
        filters = self.get(head.get("Filter"))
        names = [self.name(f) for f in (filters if isinstance(filters, list) else [filters])]
        names = [n for n in names if n]
        if self.name(head.get("Subtype")) == "Image":
            return None
        for f in names:
            if f in ("FlateDecode", "Fl"):
                d = zlib.decompressobj()
                try:
                    raw = d.decompress(raw, max(0, b.max_inflate - b.inflated))
                except zlib.error:
                    b.warn("a compressed stream could not be decoded")
                    return None
                if d.unconsumed_tail:
                    b.warn("decompression limit reached")
                    return None
                b.inflated += len(raw)
            else:
                b.warn(f"a stream uses an unsupported filter ({f})")
                return None
        return raw

    def pages(self) -> list[dict[str, Any]]:
        trailer_root = None
        for m in re.finditer(rb"/Root\s+(\d+)\s+\d+\s+R", self.data):
            trailer_root = int(m.group(1))
        out: list[dict[str, Any]] = []
        root = self.get(Ref(trailer_root)) if trailer_root is not None else None
        if not isinstance(root, dict):
            root = next(
                (
                    o
                    for o in self.objects.values()
                    if isinstance(o, dict) and self.name(o.get("Type")) == "Catalog"
                ),
                None,
            )
        seen: set[int] = set()

        def walk(node_ref: Any, inherited: dict[str, Any], depth: int) -> None:
            if depth > 64 or len(out) > 10_000:
                return
            if isinstance(node_ref, Ref):
                if node_ref.num in seen:
                    return
                seen.add(node_ref.num)
            node = self.get(node_ref)
            if not isinstance(node, dict):
                return
            inh = dict(inherited)
            for key in ("Resources",):
                if key in node:
                    inh[key] = node[key]
            kind = self.name(node.get("Type"))
            if kind == "Pages" or (kind is None and "Kids" in node):
                for kid in self.get(node.get("Kids")) or []:
                    walk(kid, inh, depth + 1)
            elif kind == "Page":
                out.append({**inh, **node})

        if isinstance(root, dict):
            walk(root.get("Pages"), {}, 0)
        if not out:
            out = [
                o
                for o in self.objects.values()
                if isinstance(o, dict) and self.name(o.get("Type")) == "Page"
            ]
        return out

    def info(self) -> dict[str, Any]:
        info = None
        for m in re.finditer(rb"/Info\s+(\d+)\s+\d+\s+R", self.data):
            info = self.get(Ref(int(m.group(1))))
        if not isinstance(info, dict):
            info = next(
                (
                    o
                    for o in self.objects.values()
                    if isinstance(o, dict)
                    and "Type" not in o
                    and any(k in o for k in ("Title", "Author", "Producer"))
                ),
                {},
            )
        meta: dict[str, Any] = {}
        for key in ("Title", "Author", "Subject", "CreationDate"):
            v = self.get(info.get(key))
            if isinstance(v, PdfString):
                meta[key.lower()] = text_string(v.raw)[:300]
        return meta


def text_string(raw: bytes) -> str:
    if raw.startswith(b"\xfe\xff"):
        return raw[2:].decode("utf-16-be", errors="replace")
    return raw.decode("cp1252", errors="replace")


# ---- fonts and CMaps --------------------------------------------------------------------------


@dataclass
class Font:
    cmap: dict[bytes, str] | None
    width: int  # code length in bytes
    two_byte: bool
    # simple fonts: code -> text from the font's /Encoding /Differences glyph names (used when
    # there is no ToUnicode map, or it lacks the code); ligatures such as "fi" live only here
    codes: dict[int, str] = field(default_factory=dict)


# Adobe glyph names seen in /Differences of LaTeX and office PDFs, beyond single letters/digits
_GLYPHS = {
    "fi": "fi", "fl": "fl", "ff": "ff", "ffi": "ffi", "ffl": "ffl", "dotlessi": "ı",
    "space": " ", "exclam": "!", "quotedbl": '"', "numbersign": "#", "dollar": "$",
    "percent": "%", "ampersand": "&", "quotesingle": "'", "quoteright": "’", "quoteleft": "‘",
    "quotedblleft": "“", "quotedblright": "”", "parenleft": "(", "parenright": ")",
    "asterisk": "*", "plus": "+", "comma": ",", "hyphen": "-", "period": ".", "slash": "/",
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6",
    "seven": "7", "eight": "8", "nine": "9", "colon": ":", "semicolon": ";", "less": "<",
    "equal": "=", "greater": ">", "question": "?", "at": "@", "bracketleft": "[",
    "backslash": "\\", "bracketright": "]", "asciicircum": "^", "underscore": "_",
    "grave": "`", "braceleft": "{", "bar": "|", "braceright": "}", "asciitilde": "~",
    "endash": "–", "emdash": "—", "bullet": "•", "dagger": "†", "daggerdbl": "‡",
    "section": "§", "paragraph": "¶", "degree": "°", "multiply": "×", "minus": "−",
    "periodcentered": "·", "ellipsis": "…", "copyright": "©", "registered": "®",
}  # fmt: skip


def glyph_text(name: str) -> str | None:
    """Text of an Adobe glyph name (``fi`` -> "fi", ``uni00E9`` -> "é"); None if unknown."""
    if len(name) == 1 and name.isalnum():
        return name
    if name in _GLYPHS:
        return _GLYPHS[name]
    m = re.fullmatch(r"uni([0-9A-F]{4})", name)
    if m:
        return chr(int(m.group(1), 16))
    base = name.split(".", 1)[0]  # "a.sc", "one.oldstyle"
    if base != name and base:
        return glyph_text(base)
    return None


def encoding_codes(enc: Any) -> dict[int, str]:
    """Code -> text from an /Encoding dictionary's /Differences array."""
    out: dict[int, str] = {}
    if not isinstance(enc, dict) or not isinstance(enc.get("Differences"), list):
        return out
    code = 0
    for item in enc["Differences"][:1024]:
        if isinstance(item, int):
            code = item
        elif isinstance(item, Name):
            t = glyph_text(item.value)
            if t is not None and 0 <= code <= 255:
                out[code] = t
            code += 1
    return out


def parse_cmap(raw: bytes) -> tuple[dict[bytes, str], int]:
    mapping: dict[bytes, str] = {}
    width = 1
    space = re.search(rb"begincodespacerange(.*?)endcodespacerange", raw, re.S)
    if space:
        first = re.search(rb"<([0-9A-Fa-f]+)>", space.group(1))
        if first:
            width = max(1, len(first.group(1)) // 2)

    def u(h: bytes) -> str:
        b = bytes.fromhex(h.decode())
        return b.decode("utf-16-be", errors="replace")

    for block in re.findall(rb"beginbfchar(.*?)endbfchar", raw, re.S):
        for src, dst in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]*)>", block):
            mapping[bytes.fromhex(src.decode())] = u(dst)
    for block in re.findall(rb"beginbfrange(.*?)endbfrange", raw, re.S):
        for lo, hi, rest in re.findall(
            rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*(<[0-9A-Fa-f]*>|\[[^\]]*\])", block
        ):
            a, z = int(lo, 16), int(hi, 16)
            size = len(lo) // 2
            if z - a > 65_535:
                continue
            if rest.startswith(b"["):
                for k, h in enumerate(re.findall(rb"<([0-9A-Fa-f]*)>", rest)):
                    if a + k <= z:
                        mapping[(a + k).to_bytes(size, "big")] = u(h)
            else:
                base = bytes.fromhex(rest[1:-1].decode())
                if not base:
                    continue
                start = int.from_bytes(base, "big")
                for k in range(z - a + 1):
                    dst = (start + k).to_bytes(len(base), "big")
                    mapping[(a + k).to_bytes(size, "big")] = dst.decode(
                        "utf-16-be", errors="replace"
                    )
    return mapping, width


def fonts_of(pdf: Pdf, page: dict[str, Any]) -> dict[str, Font]:
    res = pdf.get(page.get("Resources"))
    fonts = pdf.get(res.get("Font")) if isinstance(res, dict) else None
    out: dict[str, Font] = {}
    if not isinstance(fonts, dict):
        return out
    for key, ref in fonts.items():
        f = pdf.get(ref)
        if not isinstance(f, dict):
            continue
        two = pdf.name(f.get("Subtype")) == "Type0"
        cmap = None
        width = 2 if two else 1
        tu = f.get("ToUnicode")
        if isinstance(tu, Ref):
            raw = pdf.decode(tu.num)
            if raw:
                cmap, width = parse_cmap(raw)
        codes = {} if two else encoding_codes(pdf.get(f.get("Encoding")))
        out[key] = Font(cmap, width, two, codes)
    return out


# ---- content streams ------------------------------------------------------------------------


@dataclass
class PageText:
    text: str
    undecoded: int
    images: int


def page_text(pdf: Pdf, page: dict[str, Any]) -> PageText:
    contents = pdf.get(page.get("Contents"))
    refs = contents if isinstance(contents, list) else [page.get("Contents")]
    chunks = []
    for r in refs:
        if isinstance(r, Ref):
            raw = pdf.decode(r.num)
            if raw:
                chunks.append(raw)
    return interpret(b"\n".join(chunks), fonts_of(pdf, page), pdf)


def _decode(s: PdfString, font: Font | None) -> tuple[str, int]:
    if font is not None and font.cmap:
        out, bad, w = [], 0, font.width
        for k in range(0, len(s.raw), w):
            code = s.raw[k : k + w]
            ch = font.cmap.get(code)
            if ch is None and w == 1:
                ch = font.codes.get(code[0])
            if ch is None:
                bad += 1
            else:
                out.append(ch)
        return "".join(out), bad
    if font is not None and font.two_byte:
        return "", max(1, len(s.raw) // 2)
    if font is not None and font.codes:
        codes = font.codes
        return "".join(codes.get(b) or bytes([b]).decode("cp1252", "replace") for b in s.raw), 0
    return s.raw.decode("cp1252", errors="replace"), 0


# A TJ offset (thousandths of an em, negative moves right) at or below this is a word gap.
# Measured on arXiv LaTeX papers: kerning stays within -60..+30 while word gaps in justified
# Times text run from about -200 to -370, often exactly -250 (the space width).
WORD_GAP = -150


def interpret(stream: bytes, fonts: dict[str, Font], pdf: Pdf | None = None) -> PageText:
    out: list[str] = []
    operands: list[Any] = []
    font: Font | None = None
    undecoded = 0
    last_y: float | None = None
    array: list[Any] | None = None
    # Inline images carry raw binary data between ID and EI: cut them out before lexing.
    stream, images = re.subn(
        rb"(?<![A-Za-z])BI\b.*?\bID\b.*?\bEI(?![A-Za-z])", b" ", stream, flags=re.S
    )
    for tok, _after in tokens(stream):
        if tok == "[":
            array = []
            continue
        if tok == "]":
            operands.append(array or [])
            array = None
            continue
        if array is not None:
            array.append(tok)
            continue
        if not isinstance(tok, Op):
            operands.append(tok)
            continue
        op = tok.value
        if op == "Tf" and len(operands) >= 2 and isinstance(operands[-2], Name):
            font = fonts.get(operands[-2].value)
        elif op in ("Tj", "'", '"') and operands and isinstance(operands[-1], PdfString):
            if op != "Tj":
                out.append("\n")
            t, bad = _decode(operands[-1], font)
            out.append(t)
            undecoded += bad
        elif op == "TJ" and operands and isinstance(operands[-1], list):
            for item in operands[-1]:
                if isinstance(item, PdfString):
                    t, bad = _decode(item, font)
                    out.append(t)
                    undecoded += bad
                elif isinstance(item, int | float) and item <= WORD_GAP:
                    out.append(" ")
        elif op in ("T*",):
            out.append("\n")
        elif op in ("Td", "TD") and len(operands) >= 2:
            if isinstance(operands[-1], int | float) and operands[-1] != 0:
                out.append("\n")
            elif out and not out[-1].endswith((" ", "\n")):
                out.append(" ")
        elif op == "Tm" and len(operands) >= 6 and isinstance(operands[-1], int | float):
            y = float(operands[-1])
            if last_y is not None and y != last_y:
                out.append("\n")
            last_y = y
        elif op == "ET":
            out.append("\n")
        elif op == "Do" and pdf is not None:
            images += 1
        operands = []
    text = re.sub(r"[ \t]+\n", "\n", "".join(out))
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return PageText(text, undecoded, images)


def extract(data: bytes, *, max_inflate: int, max_streams: int) -> dict[str, Any]:
    if not data.startswith(b"%PDF-"):
        raise ToolError("malformed_document", "not a PDF file")
    if re.search(rb"/Encrypt\s", data):
        return {
            "text": "",
            "sections": [],
            "metadata": {},
            "status": "failed",
            "warnings": ["encrypted PDF: not supported"],
        }
    budget = Budget(max_inflate, max_streams)
    pdf = Pdf(data, budget)
    pages = pdf.pages()
    meta: dict[str, Any] = {"pages": len(pages), **pdf.info()}
    texts: list[str] = []
    sections: list[dict[str, Any]] = []
    offsets: list[list[int]] = []
    empty: list[int] = []
    undecoded = images = 0
    pos = 0
    for n, page in enumerate(pages, start=1):
        pt = page_text(pdf, page)
        undecoded += pt.undecoded
        images += pt.images
        offsets.append([n, pos])
        if not pt.text:
            empty.append(n)
        sections.append({"title": f"Page {n}", "level": 1, "offset": pos, "page": n})
        texts.append(pt.text)
        pos += len(pt.text) + 2
    text = "\n\n".join(texts)
    notes: list[str] = []
    used_fallback = False
    if not text.strip():
        # Content streams not reachable from the page tree: read every text stream, unpaged.
        loose = []
        for num in list(pdf.streams):
            raw = pdf.decode(num)
            if raw and b"BT" in raw:
                pt = interpret(raw, {})
                undecoded += pt.undecoded
                if pt.text:
                    loose.append(pt.text)
        if loose:
            text = "\n\n".join(loose)
            sections, offsets, used_fallback = [], [], True
            notes.append("page structure could not be used; page numbers are unavailable")
    warnings = [*budget.warnings, *notes]
    meta["page_offsets"] = offsets
    if undecoded:
        warnings.append(f"{undecoded} character code(s) could not be decoded (no ToUnicode map)")
    if images:
        warnings.append(f"{images} image(s) or form object(s) not analysed (no OCR)")
    if empty and not used_fallback and text.strip():
        warnings.append(f"no text found on page(s) {', '.join(map(str, empty[:20]))}")
    if not text.strip():
        status = "failed"
        warnings.append("no extractable text (scanned or encoded PDF; OCR is not available)")
    elif budget.warnings or undecoded or images or empty or used_fallback:
        status = "partial"
    else:
        status = "complete"
    warnings.append("text order follows the content streams; layout is approximate")
    return {
        "text": text,
        "sections": sections,
        "metadata": meta,
        "status": status,
        "warnings": warnings,
    }
