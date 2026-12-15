"""Bounded dataset loading and profiling for pattern discovery.

Reads CSV/TSV (delimiter sniffed) or JSON tables (a list of row objects, a list of lists with a
header row, ``{"columns": {name: [...]}}``, a dict of lists, or ``{"rows"|"data": [...]}``)
from bytes or text, never from a path: the caller reads the file through the workspace
confinement. Limits on bytes, rows and columns are enforced; rows beyond the row limit are
dropped with a warning. Each column gets a type (numeric, categorical, datetime, text, constant
or empty), its missing-value count (missing markers are counted, never imputed) and a unit
taken from the header when written as ``name (unit)`` or ``name [unit]``.
"""

from __future__ import annotations

import csv
import hashlib
import io
import itertools
import json
import math
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from vector.discovery import datastats as ds

MAX_BYTES = 5_000_000
MAX_ROWS = 20_000
MAX_COLUMNS = 50
MAX_CELL = 200
MAX_LEVELS = 50  # more distinct labels than this (or > 50% unique) is free text, not categories
MISSING = {"", "na", "n/a", "nan", "null", "none", "-", "?", "missing", "#n/a", "nil", "."}
_UNIT = re.compile(r"^(.*?)\s*[\(\[]\s*([^()\[\]]{1,24})\s*[\)\]]\s*$")
_THOUSANDS = re.compile(r"^[+-]?\d{1,3}(,\d{3})+(\.\d+)?$")
_DEC_COMMA = re.compile(r"^[+-]?\d+,\d+$")
_DATE_FORMATS = ("%Y/%m/%d", "%d.%m.%Y", "%Y%m%dT%H%M%S", "%Y-%m", "%d %b %Y", "%b %d %Y")
Kind = Literal["numeric", "categorical", "datetime", "text", "constant", "empty"]


class DatasetError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class Column:
    name: str  # identifier (ASCII, <= 24 chars) usable as a discovery variable
    header: str  # original header text
    kind: Kind
    unit: str | None
    values: list[float | None]  # numeric values or datetimes as POSIX seconds (UTC)
    labels: list[str | None]  # the cleaned cell text (categorical/text columns use it)
    missing: int
    parse_failures: int = 0

    def present(self) -> int:
        return len(self.values) - self.missing


@dataclass
class Table:
    columns: list[Column]
    rows: int
    source: dict[str, Any]
    warnings: list[str] = field(default_factory=list)

    def column(self, name: str) -> Column | None:
        return next((c for c in self.columns if c.name == name or c.header == name), None)


def _ident(header: str, i: int, used: set[str]) -> str:
    base = re.sub(r"[^A-Za-z0-9_]+", "_", header).strip("_")[:22] or f"col{i + 1}"
    if not base[0].isalpha():
        base = ("c" + base)[:22]
    name, k = base, 2
    while name in used:
        name = f"{base[:20]}_{k}"
        k += 1
    used.add(name)
    return name


def split_unit(header: str) -> tuple[str, str | None]:
    m = _UNIT.match(header.strip())
    if m and m.group(1).strip():
        return m.group(1).strip(), m.group(2).strip()
    return header.strip(), None


def _num(s: str, decimal_comma: bool) -> float | None:
    try:
        v = float(s)
    except ValueError:
        if _THOUSANDS.match(s):
            v = float(s.replace(",", ""))
        elif decimal_comma and _DEC_COMMA.match(s):
            v = float(s.replace(",", "."))
        else:
            return None
    return v if math.isfinite(v) else None


def _date(s: str) -> float | None:
    if len(s) < 6 or (not any(ch in s for ch in "-/.: ") and not s[:4].isdigit()):
        return None
    d: datetime | None = None
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        for f in _DATE_FORMATS:
            try:
                d = datetime.strptime(s, f)  # naive dates are taken as UTC
                break
            except ValueError:
                continue
        if d is None:
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=UTC)
    return d.timestamp()


def _cell(v: Any) -> str | None:
    if v is None:
        return None
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float) and not math.isfinite(v):
        return None
    if isinstance(v, (dict, list)):
        v = json.dumps(v, ensure_ascii=False)
    s = str(v).strip()[:MAX_CELL]
    return None if s.lower() in MISSING else s


def _infer(
    header: str, cells: list[str | None], i: int, used: set[str], decimal_comma: bool
) -> Column:
    name_part, unit = split_unit(header)
    name = _ident(name_part, i, used)
    present = [c for c in cells if c is not None]
    missing = len(cells) - len(present)
    n = len(cells)
    if not present:
        return Column(name, header, "empty", unit, [None] * n, list(cells), missing)
    nums = [_num(c, decimal_comma) if c is not None else None for c in cells]
    ok = sum(1 for c, v in zip(cells, nums, strict=True) if c is not None and v is not None)
    if ok == len(present) or (ok >= 0.95 * len(present) and ok >= 3):
        fails = len(present) - ok
        kind: Kind = "constant" if len({v for v in nums if v is not None}) < 2 else "numeric"
        return Column(name, header, kind, unit, nums, list(cells), n - ok, fails)
    dates = [_date(c) if c is not None else None for c in cells]
    okd = sum(1 for c, v in zip(cells, dates, strict=True) if c is not None and v is not None)
    if okd >= 0.95 * len(present) and okd >= 3:
        kind = "constant" if len({v for v in dates if v is not None}) < 2 else "datetime"
        return Column(name, header, kind, unit, dates, list(cells), n - okd, len(present) - okd)
    levels = len(set(present))
    if levels < 2:
        kind = "constant"
    elif levels <= MAX_LEVELS and levels <= max(2, 0.5 * len(present)):
        kind = "categorical"
    else:
        kind = "text"
    return Column(name, header, kind, unit, [None] * n, list(cells), missing)


def _rows_from_json(data: Any) -> tuple[list[str], list[list[Any]]]:
    if isinstance(data, dict):
        for key in ("rows", "data", "records"):
            if isinstance(data.get(key), list):
                return _rows_from_json(data[key])
        cols = data.get("columns") if isinstance(data.get("columns"), dict) else data
        if cols and all(isinstance(v, list) for v in cols.values()):
            headers = [str(k) for k in cols]
            length = max(len(v) for v in cols.values())
            body = [[v[r] if r < len(v) else None for v in cols.values()] for r in range(length)]
            return headers, body
        raise DatasetError("unsupported_json", "a JSON object must hold column lists or rows")
    if isinstance(data, list) and data:
        if all(isinstance(r, dict) for r in data):
            headers = list(dict.fromkeys(str(k) for r in data for k in r))
            return headers, [[r.get(h) for h in headers] for r in data]
        if all(isinstance(r, list) for r in data):
            return [str(h) for h in data[0]], [list(r) for r in data[1:]]
    raise DatasetError("unsupported_json", "JSON must be a table: rows (objects/lists) or columns")


def _decode(raw: bytes, warnings: list[str]) -> str:
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        warnings.append("the file is not valid UTF-8; decoded as Latin-1")
        return raw.decode("latin-1")


def load_table(
    data: bytes | str,
    *,
    fmt: Literal["auto", "csv", "tsv", "json"] = "auto",
    name: str = "dataset",
    max_rows: int = MAX_ROWS,
    max_columns: int = MAX_COLUMNS,
    max_bytes: int = MAX_BYTES,
) -> Table:
    raw = data.encode() if isinstance(data, str) else data
    if len(raw) > max_bytes:
        raise DatasetError(
            "too_large", f"the dataset is {len(raw)} bytes; the limit is {max_bytes}"
        )
    warnings: list[str] = []
    text = _decode(raw, warnings)
    if not text.strip():
        raise DatasetError("empty", "the dataset is empty")
    if fmt == "auto":
        low = name.lower()
        if low.endswith(".json") or text.lstrip()[:1] in ("[", "{"):
            fmt = "json"
        elif low.endswith(".tsv"):
            fmt = "tsv"
        else:
            fmt = "csv"
    delimiter: str | None = None
    if fmt == "json":
        try:
            headers, body = _rows_from_json(json.loads(text))
        except json.JSONDecodeError as exc:
            raise DatasetError("invalid_json", f"invalid JSON at line {exc.lineno}") from exc
    else:
        if fmt == "tsv":
            delimiter = "\t"
        else:
            try:
                delimiter = csv.Sniffer().sniff(text[:8192], delimiters=",;\t|").delimiter
            except csv.Error:
                delimiter = ","
        reader = csv.reader(io.StringIO(text), delimiter=delimiter)
        rows_all = [r for r in reader if any(c.strip() for c in r)]
        if not rows_all:
            raise DatasetError("empty", "the dataset has no rows")
        headers, body = rows_all[0], rows_all[1:]
    if not headers:
        raise DatasetError("no_columns", "the dataset has no header")
    if len(headers) > max_columns:
        warnings.append(
            f"{len(headers) - max_columns} column(s) beyond the limit of {max_columns} ignored"
        )
        headers = headers[:max_columns]
    truncated = len(body) > max_rows
    if truncated:
        warnings.append(f"only the first {max_rows} of {len(body)} rows were loaded")
        body = body[:max_rows]
    if not body:
        raise DatasetError("empty", "the dataset has a header but no data rows")
    ragged = sum(1 for r in body if len(r) != len(headers))
    if ragged:
        warnings.append(f"{ragged} row(s) had a different number of cells (padded/truncated)")
    width = len(headers)
    cols_cells: list[list[str | None]] = [[] for _ in range(width)]
    for r in body:
        for j in range(width):
            cols_cells[j].append(_cell(r[j]) if j < len(r) else None)
    used: set[str] = set()
    columns = [
        _infer(str(h) or f"col{j + 1}", cols_cells[j], j, used, delimiter == ";")
        for j, h in enumerate(headers)
    ]
    for c in columns:
        if c.parse_failures:
            warnings.append(
                f"{c.name}: {c.parse_failures} cell(s) were not {c.kind} values and are treated as "
                "missing"
            )
    return Table(
        columns=columns,
        rows=len(body),
        source={
            "name": name[:300],
            "format": fmt,
            "delimiter": delimiter,
            "bytes": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "rows_loaded": len(body),
            "truncated": truncated,
        },
        warnings=warnings,
    )


def _histogram(xs: list[float], bins: int = 10) -> list[dict[str, float]]:
    lo, hi = min(xs), max(xs)
    if hi <= lo:
        return [{"lo": lo, "hi": hi, "count": float(len(xs))}]
    w = (hi - lo) / bins
    counts = [0] * bins
    for x in xs:
        counts[min(int((x - lo) / w), bins - 1)] += 1
    return [
        {"lo": lo + i * w, "hi": lo + (i + 1) * w, "count": float(c)} for i, c in enumerate(counts)
    ]


def _skew(xs: list[float]) -> float | None:
    n = len(xs)
    s = ds.sd(xs)
    if n < 3 or s <= 0:
        return None
    m = ds.mean(xs)
    g = math.fsum(((x - m) / s) ** 3 for x in xs) * n / ((n - 1) * (n - 2))
    return g


def profile_column(c: Column, *, z_threshold: float = 3.5) -> dict[str, Any]:
    out: dict[str, Any] = {
        "name": c.name,
        "header": c.header,
        "kind": c.kind,
        "unit": c.unit,
        "n": c.present(),
        "missing": c.missing,
        "missing_fraction": c.missing / len(c.values) if c.values else 0.0,
    }
    if c.kind in ("numeric", "datetime"):
        idx = [i for i, v in enumerate(c.values) if v is not None]
        xs = [c.values[i] for i in idx]
        vals: list[float] = [v for v in xs if v is not None]
        s = sorted(vals)
        if c.kind == "datetime":
            gaps = sorted(b - a for a, b in itertools.pairwise(s))
            out.update(
                {
                    "min": datetime.fromtimestamp(s[0], UTC).isoformat(),
                    "max": datetime.fromtimestamp(s[-1], UTC).isoformat(),
                    "sorted_in_file": vals == s,
                    "median_gap_seconds": ds.percentile(gaps, 50) if gaps else None,
                }
            )
            return out
        q1, q3, lo, hi = ds.iqr_fences(vals)
        rz = ds.robust_z(vals)
        flagged = sorted(
            (
                {"row": idx[k] + 1, "value": vals[k], "robust_z": rz[k]}
                for k in range(len(vals))
                if abs(rz[k]) > z_threshold
            ),
            key=lambda d: -abs(d["robust_z"]),
        )
        out.update(
            {
                "mean": ds.mean(vals),
                "sd": ds.sd(vals),
                "min": s[0],
                "q1": q1,
                "median": ds.percentile(s, 50),
                "q3": q3,
                "max": s[-1],
                "skewness": _skew(vals),
                "distinct": len(set(vals)),
                "histogram": _histogram(vals),
                "outliers": {
                    "robust_z_threshold": z_threshold,
                    "robust_z": flagged[:20],
                    "robust_z_count": len(flagged),
                    "iqr_fences": [lo, hi],
                    "iqr_count": sum(1 for v in vals if v < lo or v > hi),
                },
            }
        )
    elif c.kind in ("categorical", "text", "constant"):
        counts: dict[str, int] = {}
        for lab in c.labels:
            if lab is not None:
                counts[lab] = counts.get(lab, 0) + 1
        top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
        out.update(
            {"distinct": len(counts), "top": [{"label": k, "count": v} for k, v in top[:10]]}
        )
    return out


def profile(table: Table) -> dict[str, Any]:
    return {
        "rows": table.rows,
        "columns": [profile_column(c) for c in table.columns],
        "kinds": {
            k: [c.name for c in table.columns if c.kind == k]
            for k in ("numeric", "categorical", "datetime", "text", "constant", "empty")
        },
    }
