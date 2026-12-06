"""Dimensional consistency of user-supplied physical models (Day 19.1).

Every variable a model uses is associated with a dimension taken from a unit the user (or a
cited source) gave: a parameter's ``unit``, a definition's ``unit``, a state's ``unit`` or the
dynamics' ``time_unit``. Units are read by :mod:`vector.concepts.units` (the concept engine's
own SI parser). **Nothing is guessed**: a variable without a unit, or with a unit the parser
does not know, has an *unknown* dimension and stays unknown in every result.

Expressions are parsed with Python's ``ast`` module into a tree that is only *walked*, never
compiled or evaluated; only numbers, names, ``+ - * /``, powers (``^`` or ``**``), unary signs
and calls to a fixed list of mathematical functions are accepted. Anything else (including
implicit multiplication such as ``2x``) makes the equation *not checkable* and is reported as
such.

Rules: operands of ``+``/``-``, ``min``/``max`` and the two sides of an equation must have the
same dimension; ``*``/``/`` add/subtract exponents; a power needs a numeric exponent (and a
dimensionless one); transcendental functions need dimensionless arguments; ``sqrt`` halves even
exponents. The status of each equation is one of

* ``consistent``: every variable has a known dimension and every rule holds;
* ``inconsistent``: a rule is violated by known dimensions (with the reason);
* ``partially_checked``: no violation among the known dimensions, but some are unknown;
* ``not_checkable``: the expression uses something the checker cannot analyse;
* ``no_reference``: the right-hand side was analysed but there is no declared unit on the
  left to compare it with (the inferred dimension is still reported).

The summary's ``coverage`` is ``full`` only when every equation is ``consistent``. A partial
check is never reported as a full verification.
"""

from __future__ import annotations

import ast
from fractions import Fraction
from typing import Any

from vector.concepts import units

Dims = tuple[int, int, int, int, int, int, int]
DIMLESS: Dims = (0, 0, 0, 0, 0, 0, 0)
TIME: Dims = (0, 0, 1, 0, 0, 0, 0)
BASE_SYMBOLS = ("m", "kg", "s", "A", "K", "mol", "cd")
_TRANSCENDENTAL = {
    "sin",
    "cos",
    "tan",
    "asin",
    "acos",
    "atan",
    "sinh",
    "cosh",
    "tanh",
    "exp",
    "log",
    "ln",
    "log10",
    "log2",
}
_SAME = {"abs", "floor", "ceil"}
_CONSTANTS = {"pi", "e"}
_ARABIC = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
MAX_EXPR = 500


class NotCheckable(Exception):
    pass


class Inconsistent(Exception):
    pass


def render(d: Dims | None) -> str:
    """'kg*m^2/s^3' style text; 'unknown' for None, '1' for dimensionless."""
    if d is None:
        return "unknown"
    num = [f"{s}^{e}" if e != 1 else s for s, e in zip(BASE_SYMBOLS, d, strict=True) if e > 0]
    den = [f"{s}^{-e}" if e != -1 else s for s, e in zip(BASE_SYMBOLS, d, strict=True) if e < 0]
    if not num and not den:
        return "1"
    return ("*".join(num) or "1") + ("/" + "*".join(den) if den else "")


def named(d: Dims | None) -> str:
    if d is None:
        return "unknown"
    return units.NAMES.get(d, render(d))


def dims_of_unit(unit: str | None) -> Dims | None:
    p = units.parse(unit) if unit else None
    return None if p is None else p[1]


def _mul(a: Dims, b: Dims, sign: int = 1) -> Dims:
    return tuple(x + sign * y for x, y in zip(a, b, strict=True))  # type: ignore[return-value]


def _scale(a: Dims, f: Fraction) -> Dims:
    out = [Fraction(x) * f for x in a]
    if any(x.denominator != 1 for x in out):
        raise Inconsistent(f"raising {render(a)} to {f} gives a fractional dimension")
    return tuple(int(x) for x in out)  # type: ignore[return-value]


class _Walk:
    """Infers the dimension of an expression; collects names whose dimension is unknown."""

    def __init__(self, env: dict[str, Dims | None]) -> None:
        self.env = env
        self.unknown: set[str] = set()
        self.undefined: set[str] = set()
        self.implied: list[str] = []  # numeric literals whose unit is implied by a sum

    def number(self, node: ast.expr) -> Fraction | None:
        """A numeric constant exponent (possibly signed or a simple fraction), else None."""
        if isinstance(node, ast.Constant) and isinstance(node.value, int | float):
            return Fraction(node.value).limit_denominator(1000)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub | ast.UAdd):
            v = self.number(node.operand)
            if v is None:
                return None
            return -v if isinstance(node.op, ast.USub) else v
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            a, b = self.number(node.left), self.number(node.right)
            if a is not None and b:
                return a / b
        return None

    def visit(self, node: ast.expr) -> Dims | None:
        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool) or not isinstance(node.value, int | float):
                raise NotCheckable(f"unsupported constant {node.value!r}")
            return DIMLESS
        if isinstance(node, ast.Name):
            n = node.id
            if n in _CONSTANTS:
                return DIMLESS
            if n not in self.env:
                self.undefined.add(n)
                self.unknown.add(n)
                return None
            d = self.env[n]
            if d is None:
                self.unknown.add(n)
            return d
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub | ast.UAdd):
            return self.visit(node.operand)
        if isinstance(node, ast.BinOp):
            return self.binop(node)
        if isinstance(node, ast.Call):
            return self.call(node)
        raise NotCheckable(f"unsupported construct {type(node).__name__}")

    def same(self, ds: list[Dims | None], what: str) -> Dims | None:
        known = [d for d in ds if d is not None]
        for d in known[1:]:
            if d != known[0]:
                raise Inconsistent(
                    f"{what} combines {named(known[0])} [{render(known[0])}] with "
                    f"{named(d)} [{render(d)}]"
                )
        if len(known) < len(ds):
            return known[0] if known else None
        return known[0] if known else DIMLESS

    def binop(self, node: ast.BinOp) -> Dims | None:
        op = node.op
        if isinstance(op, ast.Add | ast.Sub):
            sides = []
            for child in (node.left, node.right):
                lit = self.number(child)
                sides.append((lit, None if lit is not None else self.visit(child)))
            dims = [d for lit, d in sides if lit is None]
            if len(dims) == 1 and dims[0] not in (None, DIMLESS):
                # "T - 300": the literal's unit is implied by the other operand, not declared
                lit = next(x for x, _ in sides if x is not None)
                self.implied.append(f"{float(lit):g} (taken as {named(dims[0])})")
                return dims[0]
            return self.same([DIMLESS if lit is not None else d for lit, d in sides], "a sum")
        if isinstance(op, ast.Mult | ast.Div):
            a, b = self.visit(node.left), self.visit(node.right)
            if a is None or b is None:
                return None
            return _mul(a, b, -1 if isinstance(op, ast.Div) else 1)
        if isinstance(op, ast.Pow | ast.BitXor):  # '^' is the power operator in this language
            base = self.visit(node.left)
            exp_val = self.number(node.right)
            if exp_val is None:
                ed = self.visit(node.right)
                if ed is not None and ed != DIMLESS:
                    raise Inconsistent(f"an exponent must be dimensionless, not {named(ed)}")
                if base is not None and base != DIMLESS:
                    raise NotCheckable("a dimensional base raised to a symbolic exponent")
                return DIMLESS if base is not None else None
            return None if base is None else _scale(base, exp_val)
        raise NotCheckable(f"unsupported operator {type(op).__name__}")

    def call(self, node: ast.Call) -> Dims | None:
        if not isinstance(node.func, ast.Name) or node.keywords:
            raise NotCheckable("unsupported function call")
        fn, args = node.func.id, node.args
        if fn in _TRANSCENDENTAL:
            if len(args) != 1:
                raise NotCheckable(f"{fn} takes one argument")
            d = self.visit(args[0])
            if d is not None and d != DIMLESS:
                raise Inconsistent(f"{fn}() needs a dimensionless argument, not {named(d)}")
            return DIMLESS
        if fn == "sqrt":
            if len(args) != 1:
                raise NotCheckable("sqrt takes one argument")
            d = self.visit(args[0])
            return None if d is None else _scale(d, Fraction(1, 2))
        if fn in _SAME:
            if len(args) != 1:
                raise NotCheckable(f"{fn} takes one argument")
            return self.visit(args[0])
        if fn in ("min", "max"):
            if not args:
                raise NotCheckable(f"{fn} needs arguments")
            return self.same([self.visit(a) for a in args], f"{fn}()")
        if fn == "pow" and len(args) == 2:
            return self.binop(ast.BinOp(left=args[0], op=ast.Pow(), right=args[1]))
        raise NotCheckable(f"function {fn!r} is not supported by the dimensional checker")


def infer(expression: str, env: dict[str, Dims | None]) -> dict[str, Any]:
    """Dimension of one expression. ``env`` maps names to dimensions (None = unknown)."""
    text = expression.translate(_ARABIC).strip()
    if len(text) > MAX_EXPR:
        return {"status": "not_checkable", "reason": "expression too long"}
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError:
        return {
            "status": "not_checkable",
            "reason": "the expression cannot be analysed (implicit multiplication or "
            "unsupported syntax)",
        }
    w = _Walk(env)
    try:
        d = w.visit(tree.body)
    except NotCheckable as exc:
        return {"status": "not_checkable", "reason": str(exc)[:300]}
    except Inconsistent as exc:
        return {
            "status": "inconsistent",
            "reason": str(exc)[:300],
            "unknown": sorted(w.unknown),
            "undefined": sorted(w.undefined),
        }
    return {
        "status": "partially_checked" if (w.unknown or w.implied) else "consistent",
        "dims": d,
        "unknown": sorted(w.unknown),
        "undefined": sorted(w.undefined),
        "implied_units": w.implied[:10],
    }


def variables(spec: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Every named quantity with the unit and dimension the specification declares for it.
    Definitions without a declared unit are inferred later (``inferred: True``)."""
    out: dict[str, dict[str, Any]] = {}
    for p in spec.get("parameters", []):
        d = dims_of_unit(p.get("unit"))
        out[p["name"]] = {
            "name": p["name"],
            "kind": "parameter",
            "unit": p.get("unit"),
            "dims": d,
            "dimension": named(d),
            "basis": "declared unit" if d is not None else _why_unknown(p.get("unit")),
            "affine": units.is_affine(p.get("unit")),
        }
    for m in spec.get("models", []):
        for df in m.get("definitions", []):
            if df.get("unit"):
                d = dims_of_unit(df["unit"])
                out.setdefault(
                    df["name"],
                    {
                        "name": df["name"],
                        "kind": f"definition ({m['id']})",
                        "unit": df["unit"],
                        "dims": d,
                        "dimension": named(d),
                        "basis": "declared unit" if d is not None else _why_unknown(df["unit"]),
                        "affine": units.is_affine(df["unit"]),
                    },
                )
        dyn = m.get("dynamics") or {}
        for s in dyn.get("states", []):
            d = dims_of_unit(s.get("unit"))
            out.setdefault(
                s["name"],
                {
                    "name": s["name"],
                    "kind": f"state ({m['id']})",
                    "unit": s.get("unit"),
                    "dims": d,
                    "dimension": named(d),
                    "basis": "declared unit" if d is not None else _why_unknown(s.get("unit")),
                    "affine": units.is_affine(s.get("unit")),
                },
            )
        if dyn:
            iv = dyn.get("independent_variable", "t")
            d = dims_of_unit(dyn.get("time_unit"))
            if d is not None and d != TIME:
                d_basis = "declared time unit is not a time"
            else:
                d_basis = "declared time unit" if d is not None else "no time unit declared"
            out.setdefault(
                iv,
                {
                    "name": iv,
                    "kind": f"independent variable ({m['id']})",
                    "unit": dyn.get("time_unit"),
                    "dims": d,
                    "dimension": named(d),
                    "basis": d_basis,
                    "affine": False,
                },
            )
    return out


def _why_unknown(unit: str | None) -> str:
    return "no unit given (dimension unknown)" if not unit else f"unit {unit!r} not recognised"


def _compare(eq: dict[str, Any], lhs: Dims | None, res: dict[str, Any], what: str) -> None:
    eq.update(
        status=res["status"],
        unknown=res.get("unknown", []),
        undefined=res.get("undefined", []),
    )
    if res["status"] in ("not_checkable", "inconsistent"):
        eq["reason"] = res["reason"]
        return
    rhs = res["dims"]
    eq["inferred"] = named(rhs)
    eq["inferred_dims"] = render(rhs)
    if lhs is None:
        if res["status"] == "consistent":
            eq["status"] = "no_reference"
            eq["reason"] = f"no declared unit for {what}; inferred {named(rhs)} [{render(rhs)}]"
        else:
            eq["reason"] = f"no declared unit for {what} and some inputs have unknown dimensions"
        return
    if rhs is None:
        eq["status"] = "partially_checked"
        eq["reason"] = "the right-hand side depends on quantities of unknown dimension"
        return
    if rhs != lhs:
        eq["status"] = "inconsistent"
        eq["reason"] = (
            f"{what} is {named(lhs)} [{render(lhs)}] but the expression gives {named(rhs)} "
            f"[{render(rhs)}]"
        )
        return
    if res.get("implied_units"):
        eq["implied_units"] = res["implied_units"]
    if res["status"] == "partially_checked":
        bits = []
        if res["unknown"]:
            bits.append(", ".join(res["unknown"][:8]) + " of unknown dimension")
        if res.get("implied_units"):
            bits.append(
                "numeric literal(s) with an implied, undeclared unit: "
                + ", ".join(res["implied_units"][:4])
            )
        eq["reason"] = "matches among the known dimensions; " + "; ".join(bits)
    else:
        eq["reason"] = f"both sides are {named(lhs)} [{render(lhs)}]"


def check(spec: dict[str, Any]) -> dict[str, Any]:
    """Dimensional checks of every model equation, parameter expression and target in the
    specification. See the module docstring for the statuses."""
    var = variables(spec)
    env: dict[str, Dims | None] = {k: v["dims"] for k, v in var.items()}
    equations: list[dict[str, Any]] = []
    params = {p["name"]: p for p in spec.get("parameters", [])}
    # derived parameters (expression over other parameters)
    for p in spec.get("parameters", []):
        if not p.get("expression"):
            continue
        eq: dict[str, Any] = {
            "where": "parameter",
            "name": p["name"],
            "equation": f"{p['name']} = {p['expression']}",
            "declared_unit": p.get("unit"),
        }
        _compare(eq, env.get(p["name"]), infer(p["expression"], env), p["name"])
        equations.append(eq)
    for m in spec.get("models", []):
        for df in m.get("definitions", []):
            eq = {
                "where": f"model {m['id']}",
                "name": df["name"],
                "equation": f"{df['name']} = {df['expression']}",
                "declared_unit": df.get("unit") or (params.get(df["name"]) or {}).get("unit"),
            }
            res = infer(df["expression"], env)
            _compare(eq, env.get(df["name"]), res, df["name"])
            # an undeclared definition gets its inferred dimension (marked as inferred) so later
            # definitions can use it; it never becomes a declared unit
            if env.get(df["name"]) is None and res.get("dims") is not None and not res["unknown"]:
                env[df["name"]] = res["dims"]
                var.setdefault(
                    df["name"],
                    {
                        "name": df["name"],
                        "kind": f"definition ({m['id']})",
                        "unit": None,
                        "dims": res["dims"],
                        "dimension": named(res["dims"]),
                        "basis": "inferred from its expression (no declared unit)",
                        "affine": False,
                    },
                )
            equations.append(eq)
        dyn = m.get("dynamics") or {}
        iv = dyn.get("independent_variable", "t")
        tdims = env.get(iv)
        for state, expr in (dyn.get("equations") or {}).items():
            sd = env.get(state)
            lhs = None if (sd is None or tdims is None) else _mul(sd, tdims, -1)
            eq = {
                "where": f"model {m['id']} dynamics",
                "name": f"d{state}/d{iv}",
                "equation": f"d{state}/d{iv} = {expr}",
                "declared_unit": None,
            }
            res = infer(expr, env)
            _compare(eq, lhs, res, f"d{state}/d{iv}")
            if lhs is None and eq["status"] in ("no_reference", "partially_checked"):
                missing = [n for n, d in ((state, sd), (iv, tdims)) if d is None]
                eq["reason"] = (
                    "cannot compare: unknown dimension of "
                    + ", ".join(missing)
                    + "; "
                    + eq["reason"]
                )
                eq["status"] = (
                    "partially_checked" if res["status"] != "consistent" else "no_reference"
                )
            equations.append(eq)
    # targets on named quantities: the target unit must match the quantity's dimension
    targets: list[dict[str, Any]] = []
    for r in [*spec.get("requirements", []), *spec.get("constraints", [])]:
        t = r.get("target")
        if not t:
            continue
        qd = env.get(t["quantity"])
        td = dims_of_unit(t.get("unit"))
        if t["quantity"] not in env:
            status, reason = "not_checkable", "the quantity is not a parameter or model output"
        elif qd is None or td is None:
            status = "partially_checked"
            reason = "unknown dimension of " + (
                t["quantity"] if qd is None else f"the target unit {t.get('unit')!r}"
            )
        elif qd != td:
            status = "inconsistent"
            reason = (
                f"{t['quantity']} is {named(qd)} but the target is in {t.get('unit')} ({named(td)})"
            )
        else:
            status, reason = "consistent", f"both {named(qd)}"
        targets.append(
            {
                "id": r["id"],
                "quantity": t["quantity"],
                "unit": t.get("unit"),
                "status": status,
                "reason": reason,
            }
        )
    statuses = [e["status"] for e in equations]
    counts = {s: statuses.count(s) for s in sorted(set(statuses))}
    if not equations:
        coverage = "none"
    elif all(s == "consistent" for s in statuses):
        coverage = "full"
    elif any(s in ("consistent", "partially_checked", "no_reference") for s in statuses):
        coverage = "partial"
    else:
        coverage = "none"
    unknown = sorted(n for n, v in var.items() if v["dims"] is None)
    return {
        "schema_version": "concept.dimensions.v1",
        "variables": [
            {k: v for k, v in x.items() if k != "dims"} | {"dims": render(x["dims"])}
            for x in var.values()
        ],
        "unknown_dimensions": unknown,
        "equations": equations,
        "targets": targets,
        "counts": counts,
        "inconsistent": [e for e in equations if e["status"] == "inconsistent"]
        + [t for t in targets if t["status"] == "inconsistent"],
        "coverage": coverage,
        "statement": _statement(coverage, counts, unknown),
    }


def _statement(coverage: str, counts: dict[str, int], unknown: list[str]) -> str:
    if coverage == "none" and not counts:
        return "no equations to check"
    if coverage == "full":
        return (
            "every equation is dimensionally consistent (dimensions only; values, signs and "
            "physical validity are not checked)"
        )
    parts = ", ".join(f"{n} {s.replace('_', ' ')}" for s, n in counts.items())
    tail = f"; unknown dimensions: {', '.join(unknown[:10])}" if unknown else ""
    return f"partial dimensional check ({parts}){tail}: not a full verification"
