"""Paths into tool outputs, argument references between steps, and acceptance checks."""

from __future__ import annotations

import math
from typing import Any

from vector.missions.schema import Check, CheckResult, CrossCheck, MissionError

_MISSING = object()


def get_path(obj: Any, path: str) -> Any:
    """Follow a dotted path (``data.analyses.0.meshed``). ``*`` maps over a list and returns a
    list. Returns ``_MISSING`` when any segment is absent."""
    parts = [p for p in path.split(".") if p]
    return _walk(obj, parts)


def _walk(obj: Any, parts: list[str]) -> Any:
    if not parts:
        return obj
    head, rest = parts[0], parts[1:]
    if head == "*":
        if not isinstance(obj, list):
            return _MISSING
        vals = [_walk(x, rest) for x in obj]
        return _MISSING if any(v is _MISSING for v in vals) else vals
    if isinstance(obj, dict):
        return _walk(obj[head], rest) if head in obj else _MISSING
    if isinstance(obj, list) and head.lstrip("-").isdigit():
        i = int(head)
        return _walk(obj[i], rest) if -len(obj) <= i < len(obj) else _MISSING
    return _MISSING


def is_missing(v: Any) -> bool:
    return v is _MISSING


def split_ref(ref: str) -> tuple[str, str]:
    step, _, path = ref.partition(".")
    if not step or not path:
        raise MissionError("invalid_reference", f"reference {ref!r} must be 'S<n>.<path>'")
    return step, path


def refs_in(value: Any) -> list[str]:
    """Every ``{"$ref": "S1.path"}`` inside an argument structure."""
    if isinstance(value, dict):
        if set(value) == {"$ref"} and isinstance(value["$ref"], str):
            return [value["$ref"]]
        return [r for v in value.values() for r in refs_in(v)]
    if isinstance(value, list):
        return [r for v in value for r in refs_in(v)]
    return []


def resolve(value: Any, outputs: dict[str, Any]) -> Any:
    """Replace every reference with the value from the referenced step's output."""
    if isinstance(value, dict):
        if set(value) == {"$ref"} and isinstance(value["$ref"], str):
            step, path = split_ref(value["$ref"])
            if step not in outputs:
                raise MissionError("unresolved_reference", f"{step} has no output", ref=step)
            got = get_path(outputs[step], path)
            if got is _MISSING:
                raise MissionError(
                    "unresolved_reference",
                    f"{value['$ref']} does not exist in the output of {step}",
                    ref=value["$ref"],
                )
            return got
        return {k: resolve(v, outputs) for k, v in value.items()}
    if isinstance(value, list):
        return [resolve(v, outputs) for v in value]
    return value


def _short(v: Any) -> Any:
    if isinstance(v, (int, float, bool)) or v is None:
        return v
    if isinstance(v, str):
        return v[:120]
    if isinstance(v, list):
        return [_short(x) for x in v[:12]]
    return f"<{type(v).__name__}>"


def _num(v: Any) -> float | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)) and math.isfinite(v):
        return float(v)
    return None


def _approx(a: float, b: float, rel: float, abs_: float = 0.0) -> bool:
    return abs(a - b) <= max(rel * max(abs(a), abs(b)), abs_)


def _holds(op: str, v: Any, expected: Any, rel: float) -> bool | None:
    """True/False, or None when the comparison is not meaningful for these values."""
    if op == "exists":
        return True
    if op == "truthy":
        return bool(v)
    if op == "eq":
        return bool(v == expected)
    if op == "ne":
        return bool(v != expected)
    if op == "len_gte":
        return len(v) >= expected if isinstance(v, (list, dict, str)) else None
    a, b = _num(v), _num(expected)
    if a is None or b is None:
        return None
    if op == "gte":
        return a >= b
    if op == "lte":
        return a <= b
    if op == "approx":
        return _approx(a, b, rel)
    return None


def evaluate(check: Check, output: Any) -> CheckResult:
    base = {"id": check.id, "description": check.description, "expected": _short(check.value)}
    got = get_path(output, check.path)
    if got is _MISSING:
        return CheckResult(
            **base,
            status="failed" if check.op == "exists" else "not_evaluable",
            detail=f"{check.path} is not in the output",
        )
    values = got if "*" in check.path.split(".") else [got]
    if "*" in check.path.split(".") and not values:
        return CheckResult(**base, status="not_evaluable", observed=[], detail="empty list")
    outcomes = [_holds(check.op, v, check.value, check.rel_tol) for v in values]
    if any(o is None for o in outcomes):
        return CheckResult(
            **base, status="not_evaluable", observed=_short(got), detail="not comparable"
        )
    ok = all(outcomes)
    if check.op == "len_gte":  # the length is what was compared, so it is what is reported
        lengths = [len(v) if isinstance(v, (list, dict, str)) else v for v in values]
        got = lengths if "*" in check.path.split(".") else lengths[0]
    return CheckResult(
        **base,
        status="passed" if ok else "failed",
        observed=_short(got),
        detail="" if ok else f"{sum(not o for o in outcomes)} of {len(outcomes)} value(s) fail",
    )


def cross_check(cc: CrossCheck, outputs: dict[str, Any]) -> CheckResult:
    base = {"id": cc.id, "description": cc.description}
    vals = []
    for ref in (cc.left, cc.right):
        step, path = split_ref(ref)
        got = get_path(outputs[step], path) if step in outputs else _MISSING
        if got is _MISSING:
            return CheckResult(**base, status="not_evaluable", detail=f"{ref} is not available")
        vals.append(got)
    a, b = _num(vals[0]), _num(vals[1])
    if a is None or b is None:
        return CheckResult(**base, status="not_evaluable", detail="values are not numbers")
    a *= cc.scale
    ok = _approx(a, b, cc.rel_tol, cc.abs_tol)
    return CheckResult(
        **base,
        status="passed" if ok else "failed",
        observed=a,
        expected=b,
        detail=f"|difference| = {abs(a - b):.3g} (relative tolerance {cc.rel_tol:g})",
    )
