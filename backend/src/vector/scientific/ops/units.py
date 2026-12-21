"""Physical quantities and units with Pint.

Units are never dropped silently: arithmetic is done on Pint quantities, and an operation that
mixes incompatible dimensions fails with a structured ``dimension_mismatch`` error naming both
dimensions. Unit text is normalised (Arabic unit names, °C, µ, Ω, superscripts), validated
against a small alphabet and parsed with Pint's own unit parser (no Python evaluation).
Dimensional bookkeeping is checked independently by an exponent calculation in this module.
"""

from __future__ import annotations

import math
import re
from decimal import Decimal
from typing import Any

from vector.scientific.errors import ComputeError
from vector.scientific.expr import Bin, Call, Const, Name, Neg, Node, Num, compile_numeric, parse
from vector.scientific.expr import constant_value as _const
from vector.scientific.limits import ComputeLimits
from vector.scientific.ops import OpResult, load
from vector.scientific.specs import DimensionalCheckSpec, QuantitySpec, UnitConvertSpec
from vector.scientific.verify import Check, close

# Arabic unit names (two-word phrases first). Unknown Arabic words are rejected, not guessed.
ARABIC_UNITS: dict[str, str] = {
    "درجة مئوية": "degC",
    "ضغط جوي": "atm",
    "كيلو متر": "kilometer",
    "كيلومتر": "kilometer",
    "كم": "kilometer",
    "متر": "meter",
    "سنتيمتر": "centimeter",
    "سم": "centimeter",
    "مليمتر": "millimeter",
    "ملم": "millimeter",
    "ميل": "mile",
    "قدم": "foot",
    "بوصة": "inch",
    "ثانية": "second",
    "ثوان": "second",
    "دقيقة": "minute",
    "ساعة": "hour",
    "يوم": "day",
    "كيلوغرام": "kilogram",
    "كيلوجرام": "kilogram",
    "كغ": "kilogram",
    "كجم": "kilogram",
    "غرام": "gram",
    "جرام": "gram",
    "طن": "metric_ton",
    "لتر": "liter",
    "مليلتر": "milliliter",
    "نيوتن": "newton",
    "جول": "joule",
    "كيلوجول": "kilojoule",
    "واط": "watt",
    "كيلوواط": "kilowatt",
    "فولت": "volt",
    "أمبير": "ampere",
    "امبير": "ampere",
    "أوم": "ohm",
    "اوم": "ohm",
    "كولوم": "coulomb",
    "باسكال": "pascal",
    "بار": "bar",
    "كلفن": "kelvin",
    "مئوية": "degC",
    "فهرنهايت": "degF",
    "مول": "mole",
    "هرتز": "hertz",
    "سعرة": "calorie",
    "كالوري": "calorie",
}
_SYMBOLS = [
    ("°C", "degC"),
    ("℃", "degC"),
    ("°F", "degF"),
    ("℉", "degF"),
    ("°", "degree"),
    ("µ", "u"),
    ("μ", "u"),
    ("Ω", "ohm"),
    ("²", "^2"),
    ("³", "^3"),
    ("·", "*"),
    ("×", "*"),
]
_ARABIC_WORDS = re.compile(r"[؀-ۿ]+(?:\s+[؀-ۿ]+)?")
_UNIT_ALPHABET = re.compile(r"[A-Za-z0-9_ */^().\-]+")

_UREG: Any = None


def registry() -> Any:
    global _UREG
    if _UREG is None:
        pint = load("pint")
        _UREG = pint.UnitRegistry()  # default definitions file, read only; no cache folder
    return _UREG


_DIMENSIONLESS = frozenset({"-", "–", "—", "1", "none", "unitless", "dimensionless", "بدون وحدة"})


def normalise_unit(text: str) -> tuple[str, list[str]]:
    notes: list[str] = []
    out = text.strip()
    if out.lower() in _DIMENSIONLESS:
        # observed live: a planner wrote unit "-" for a plain number
        return "dimensionless", [
            f"{text!r} read as dimensionless"
        ] if out != "dimensionless" else []
    for a, b in _SYMBOLS:
        if a in out:
            out = out.replace(a, b)
            notes.append(f"{a} read as {b}")

    def arabic(m: re.Match[str]) -> str:
        phrase = m.group(0)
        if phrase in ARABIC_UNITS:
            return ARABIC_UNITS[phrase]
        words = phrase.split()
        if all(w in ARABIC_UNITS for w in words):
            return " * ".join(ARABIC_UNITS[w] for w in words)
        raise ComputeError("invalid_unit", f"unknown unit name {phrase!r}", unit=text)

    replaced = _ARABIC_WORDS.sub(arabic, out)
    if replaced != out:
        notes.append("Arabic unit names translated")
    out = replaced.replace("/", " / ").strip()
    out = re.sub(r"\s+", " ", out)
    if not out or not _UNIT_ALPHABET.fullmatch(out):
        raise ComputeError("invalid_unit", f"unsupported characters in unit {text!r}", unit=text)
    return out, notes


def unit(text: str) -> tuple[Any, str, list[str]]:
    pint = load("pint")
    u, notes = normalise_unit(text)
    try:
        parsed = registry().parse_units(u)
    except (
        pint.UndefinedUnitError,
        pint.errors.DefinitionSyntaxError,
        ValueError,
        AttributeError,
        TypeError,
    ) as exc:
        raise ComputeError("invalid_unit", f"unknown or invalid unit {text!r}", unit=text) from exc
    return parsed, u, notes


def dim_text(d: Any) -> str:
    s = str(d).replace(" ** ", "^").replace("**", "^")
    return s if s else "dimensionless"


def _mismatch(exc: Any, where: str) -> ComputeError:
    return ComputeError(
        "dimension_mismatch",
        f"{where}: incompatible dimensions {dim_text(exc.dim1)} and {dim_text(exc.dim2)}",
        dimensions=[dim_text(exc.dim1), dim_text(exc.dim2)],
    )


def _offset(exc: Exception) -> ComputeError:
    return ComputeError(
        "invalid_request",
        "temperatures on an offset scale (degC, degF) cannot be multiplied or added directly: "
        "use kelvin or a temperature difference (delta_degC)",
        detail=str(exc)[:200],
    )


def _magnitude_dimless(q: Any) -> float:
    if hasattr(q, "to"):
        return float(q.to("dimensionless").magnitude)
    return float(q)


def qeval(node: Node, env: dict[str, Any]) -> Any:
    """Evaluate a tree over Pint quantities (numbers are dimensionless)."""
    pint = load("pint")
    try:
        if isinstance(node, Num):
            return float(Decimal(node.text))
        if isinstance(node, Const):
            if node.name == "oo":
                raise ComputeError("invalid_request", "infinity is not a quantity")
            return {"pi": math.pi, "e": math.e}[node.name]
        if isinstance(node, Name):
            if node.id not in env:
                raise ComputeError("invalid_request", f"no quantity named {node.id!r}")
            return env[node.id]
        if isinstance(node, Neg):
            return -qeval(node.arg, env)
        if isinstance(node, Call):
            args = [qeval(a, env) for a in node.args]
            if node.fn == "sqrt":
                return args[0] ** 0.5
            if node.fn == "cbrt":
                return args[0] ** (1 / 3)
            if node.fn == "abs":
                return abs(args[0])
            if node.fn in ("min", "max"):
                return (min if node.fn == "min" else max)(args)
            from vector.scientific.expr import MATH

            return MATH[node.fn](*[_magnitude_dimless(a) for a in args])
        assert isinstance(node, Bin)
        a = qeval(node.left, env)
        if node.op == "^":
            e = _const(node.right)
            if e is None or not math.isfinite(e):
                raise ComputeError(
                    "invalid_request", "an exponent on a quantity must be a constant number"
                )
            return a ** (int(e) if e == int(e) else e)
        b = qeval(node.right, env)
        if node.op == "+":
            return a + b
        if node.op == "-":
            return a - b
        if node.op == "*":
            return a * b
        return a / b
    except pint.DimensionalityError as exc:
        raise _mismatch(exc, "in the expression") from exc
    except pint.OffsetUnitCalculusError as exc:
        raise _offset(exc) from exc
    except ZeroDivisionError as exc:
        raise ComputeError("numerical_error", "division by zero") from exc


Dims = dict[str, float]


def dims_of(node: Node, env: dict[str, Dims], problems: list[str]) -> Dims:
    """Independent dimension bookkeeping (exponents of base dimensions)."""

    def same(a: Dims, b: Dims) -> bool:
        keys = set(a) | set(b)
        return all(abs(a.get(k, 0) - b.get(k, 0)) < 1e-12 for k in keys)

    def fmt(d: Dims) -> str:
        parts = [f"{k}^{v:g}" if v != 1 else k for k, v in sorted(d.items()) if v]
        return " * ".join(parts) or "dimensionless"

    if isinstance(node, Num | Const):
        return {}
    if isinstance(node, Name):
        return dict(env.get(node.id, {}))
    if isinstance(node, Neg):
        return dims_of(node.arg, env, problems)
    if isinstance(node, Call):
        ds = [dims_of(a, env, problems) for a in node.args]
        if node.fn == "sqrt":
            return {k: v / 2 for k, v in ds[0].items()}
        if node.fn == "cbrt":
            return {k: v / 3 for k, v in ds[0].items()}
        if node.fn in ("abs", "min", "max"):
            if any(not same(ds[0], d) for d in ds[1:]):
                problems.append(f"{node.fn} of quantities with different dimensions")
            return ds[0]
        for d in ds:
            if any(abs(v) > 1e-12 for v in d.values()):
                problems.append(f"{node.fn}() needs a dimensionless argument, got {fmt(d)}")
        return {}
    assert isinstance(node, Bin)
    a = dims_of(node.left, env, problems)
    if node.op == "^":
        e = _const(node.right)
        return {k: v * (e or 0) for k, v in a.items()}
    b = dims_of(node.right, env, problems)
    if node.op in "+-":
        if not same(a, b):
            problems.append(
                f"cannot {'add' if node.op == '+' else 'subtract'} {fmt(a)} and {fmt(b)}"
            )
        return a
    sign = 1 if node.op == "*" else -1
    out = dict(a)
    for k, v in b.items():
        out[k] = out.get(k, 0) + sign * v
    return {k: v for k, v in out.items() if abs(v) > 1e-12}


def _dims(q: Any) -> Dims:
    d = getattr(q, "dimensionality", {})
    return {str(k): float(v) for k, v in dict(d).items() if v}


def _env(quantities: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str], list[str]]:
    ureg = registry()
    env, units, notes = {}, {}, []
    for name, q in quantities.items():
        u, ut, n = unit(q.unit)
        env[name] = ureg.Quantity(q.value, u)
        units[name] = ut
        notes += n
    return env, units, notes


def _offset_units(env: dict[str, Any]) -> bool:
    return any(not q._ok_for_muldiv() for q in env.values() if hasattr(q, "_ok_for_muldiv"))


# ---- operations -----------------------------------------------------------------------------


def convert(spec: UnitConvertSpec, limits: ComputeLimits) -> OpResult:
    pint = load("pint")
    ureg = registry()
    fu, fs, n1 = unit(spec.from_unit)
    tu, ts, n2 = unit(spec.to_unit)
    q = ureg.Quantity(spec.value, fu)
    try:
        r = q.to(tu)
    except pint.DimensionalityError as exc:
        raise _mismatch(exc, f"cannot convert {fs} to {ts}") from exc
    back = r.to(fu)
    checks = [
        Check(
            method="dimensional_analysis",
            kind="symbolic",
            outcome="passed" if _dims(q) == _dims(r) else "failed",
            coverage="partial",
            detail=f"both units have dimension {dim_text(q.dimensionality)}",
        ),
        Check(
            method="round_trip",
            kind="numerical",
            outcome="passed" if close(float(back.magnitude), spec.value, 1e-12) else "failed",
            detail="converting the result back gives the input value",
            tolerance=1e-12,
        ),
    ]
    return OpResult(
        output={
            "value": float(r.magnitude),
            "unit": ts,
            "from": {"value": spec.value, "unit": fs},
            "dimension": dim_text(q.dimensionality),
        },
        method="Pint unit conversion",
        checks=checks,
        normalized={"from_unit": fs, "to_unit": ts, "notes": n1 + n2},
        input_units={"value": fs},
        output_units=ts,
        limitations=[
            "conversion factors come from Pint's unit definitions; the round trip checks "
            "consistency, not the definitions themselves"
        ],
        precision="double precision",
    )


def quantity(spec: QuantitySpec, limits: ComputeLimits) -> OpResult:
    pint = load("pint")
    p = parse(spec.expression, limits, allow=list(spec.quantities))
    env, units, notes = _env(spec.quantities)
    r = qeval(p.tree, env)
    ureg = registry()
    if not hasattr(r, "units"):
        r = ureg.Quantity(r, "dimensionless")
    target = None
    if spec.to_unit:
        tu, target, n = unit(spec.to_unit)
        notes += n
        try:
            r = r.to(tu)
        except pint.DimensionalityError as exc:
            raise _mismatch(exc, f"the result cannot be expressed in {target}") from exc
    else:
        r = r.to_reduced_units()
    problems: list[str] = []
    d_independent = dims_of(p.tree, {k: _dims(v) for k, v in env.items()}, problems)
    rd = _dims(r)
    same = not problems and all(
        abs(d_independent.get(k, 0) - rd.get(k, 0)) < 1e-9 for k in set(rd) | set(d_independent)
    )
    checks = [
        Check(
            method="dimensional_analysis",
            kind="symbolic",
            outcome="passed" if same else "failed",
            coverage="partial",
            detail="independent exponent bookkeeping gives the same dimension",
        )
    ]
    if not _offset_units(env):
        try:
            base = {k: float(v.to_base_units().magnitude) for k, v in env.items()}
            f = compile_numeric(p.tree, list(base))
            fv = f([base[k] for k in base])
            rv = float(r.to_base_units().magnitude)
            checks.append(
                Check(
                    method="independent_method",
                    kind="numerical",
                    outcome="passed" if close(fv, rv, 1e-9) else "failed",
                    detail="plain arithmetic on SI base-unit magnitudes gives the same value",
                    tolerance=1e-9,
                )
            )
        except (ValueError, ZeroDivisionError, OverflowError, TypeError) as exc:
            checks.append(
                Check(
                    method="independent_method",
                    kind="numerical",
                    outcome="inconclusive",
                    detail=f"base-unit evaluation failed: {type(exc).__name__}",
                )
            )
    out_unit = target or dim_text(r.units) or "dimensionless"
    return OpResult(
        output={
            "value": float(r.magnitude),
            "unit": out_unit,
            "dimension": dim_text(r.dimensionality),
        },
        method="Pint quantity arithmetic",
        checks=checks,
        normalized={"expression": p.canonical, "units": units, "notes": p.notes + notes},
        input_units=units,
        output_units=out_unit,
        precision="double precision",
    )


def dimensional_check(spec: DimensionalCheckSpec, limits: ComputeLimits) -> OpResult:
    pint = load("pint")
    from vector.scientific.expr import parse_equation

    env, units, notes = _env(spec.quantities)
    env_dims = {k: _dims(v) for k, v in env.items()}
    problems: list[str] = []
    allowed = list(spec.quantities)
    out: dict[str, Any] = {}
    if spec.equation is not None:
        lhs, rhs = parse_equation(spec.equation, limits)
        for side in (lhs, rhs):
            bad = [v for v in side.variables if v not in allowed]
            if bad:
                raise ComputeError("invalid_request", f"unknown quantity: {', '.join(bad)}")
        dl = dims_of(lhs.tree, env_dims, problems)
        dr = dims_of(rhs.tree, env_dims, problems)
        keys = set(dl) | set(dr)
        if any(abs(dl.get(k, 0) - dr.get(k, 0)) > 1e-12 for k in keys):
            problems.append("the two sides of the equation have different dimensions")
        trees = [lhs.tree, rhs.tree]
        out["lhs_dimension"] = _fmt(dl)
        out["rhs_dimension"] = _fmt(dr)
        normal = f"{lhs.canonical} = {rhs.canonical}"
        result_dims = dl
    else:
        assert spec.expression is not None
        p = parse(spec.expression, limits, allow=allowed)
        result_dims = dims_of(p.tree, env_dims, problems)
        trees = [p.tree]
        out["dimension"] = _fmt(result_dims)
        normal = p.canonical
    if spec.expected_unit:
        eu, es, n = unit(spec.expected_unit)
        notes += n
        ed = _dims(registry().Quantity(1, eu))
        keys = set(ed) | set(result_dims)
        matches = all(abs(ed.get(k, 0) - result_dims.get(k, 0)) < 1e-12 for k in keys)
        out["expected"] = {"unit": es, "dimension": _fmt(ed), "matches": matches}
        if not matches:
            problems.append(f"the result does not have the dimension of {es}")
    consistent = not problems
    out["consistent"] = consistent
    out["problems"] = problems
    # independent check: Pint arithmetic must fail exactly when an inconsistency was found
    pint_failed = False
    for t in trees:
        try:
            qeval(t, env)
        except ComputeError as exc:
            if exc.code == "dimension_mismatch":
                pint_failed = True
    internal = [
        p
        for p in problems
        if p.startswith(("cannot", "abs", "min", "max")) or "dimensionless argument" in p
    ]
    agree = pint_failed == bool(internal)
    checks = [
        Check(
            method="independent_method",
            kind="symbolic",
            outcome="passed" if agree else "failed",
            detail="Pint quantity arithmetic agrees with the exponent bookkeeping",
        )
    ]
    del pint
    return OpResult(
        output=out,
        method="dimensional analysis by exponents of base dimensions",
        checks=checks,
        normalized={"expression": normal, "units": units, "notes": notes},
        input_units=units,
        limitations=[
            "dimensional consistency is necessary for a physical relation, not sufficient: "
            "a consistent equation can still be wrong (for example a missing factor of 2)"
        ],
        precision="exact (rational exponents)",
        convergence="exact",
    )


def _fmt(d: Dims) -> str:
    parts = [f"{k}^{v:g}" if v != 1 else k for k, v in sorted(d.items()) if abs(v) > 1e-12]
    return " * ".join(parts) or "dimensionless"
