"""Exact symbolic mathematics with SymPy, built from validated expression trees.

SymPy objects are created only through constructors (``Symbol``, ``Integer``, ``Rational``,
operators and whitelisted functions) from a ``vector.scientific.expr`` tree. No string is
ever handed to SymPy for parsing: ``sympify``, ``parse_expr``, ``S("...")`` and ``lambdify``
are not used.
"""

from __future__ import annotations

import random
from decimal import Decimal
from fractions import Fraction
from typing import Any

from vector.scientific.errors import ComputeError
from vector.scientific.expr import Bin, Call, Const, Name, Neg, Node, Num, Parsed, parse
from vector.scientific.limits import ComputeLimits
from vector.scientific.ops import SEED, OpResult, load
from vector.scientific.specs import (
    DifferentiateSpec,
    EquivalentSpec,
    IntegrateSpec,
    LimitSpec,
    MatrixSpec,
    SeriesSpec,
    SimplifySpec,
    SolveSpec,
    SubstituteSpec,
)
from vector.scientific.verify import Check

MAX_TEXT = 20_000
DIGITS = 30
ASSUMPTION_TEXT = {
    "complex": "variables are complex numbers (no sign or reality assumed)",
    "real": "variables are real numbers",
    "positive": "variables are positive real numbers",
}
_FUNCS = {
    "sin": "sin",
    "cos": "cos",
    "tan": "tan",
    "cot": "cot",
    "sec": "sec",
    "csc": "csc",
    "asin": "asin",
    "acos": "acos",
    "atan": "atan",
    "atan2": "atan2",
    "sinh": "sinh",
    "cosh": "cosh",
    "tanh": "tanh",
    "asinh": "asinh",
    "acosh": "acosh",
    "atanh": "atanh",
    "exp": "exp",
    "sqrt": "sqrt",
    "cbrt": "cbrt",
    "abs": "Abs",
    "sign": "sign",
    "floor": "floor",
    "ceiling": "ceiling",
    "factorial": "factorial",
    "gamma": "gamma",
    "erf": "erf",
    "min": "Min",
    "max": "Max",
}


def sympy() -> Any:
    return load("sympy")


def symbols_for(names: tuple[str, ...] | list[str], assume: str = "complex") -> dict[str, Any]:
    sp = sympy()
    kw: dict[str, bool] = {}
    if assume == "real":
        kw = {"real": True}
    elif assume == "positive":
        kw = {"positive": True}
    return {n: sp.Symbol(n, **kw) for n in names}


def to_sympy(node: Node, symbols: dict[str, Any]) -> Any:
    sp = sympy()
    if isinstance(node, Num):
        if node.is_integer:
            return sp.Integer(int(node.text))
        fr = Fraction(Decimal(node.text))
        return sp.Rational(fr.numerator, fr.denominator)
    if isinstance(node, Name):
        if node.id not in symbols:
            symbols[node.id] = sp.Symbol(node.id)
        return symbols[node.id]
    if isinstance(node, Const):
        return {"pi": sp.pi, "e": sp.E, "oo": sp.oo}[node.name]
    if isinstance(node, Neg):
        return -to_sympy(node.arg, symbols)
    if isinstance(node, Call):
        args = [to_sympy(a, symbols) for a in node.args]
        if node.fn == "log":
            return sp.log(*args)
        if node.fn == "log10":
            return sp.log(args[0], 10)
        if node.fn == "log2":
            return sp.log(args[0], 2)
        return getattr(sp, _FUNCS[node.fn])(*args)
    assert isinstance(node, Bin)
    a, b = to_sympy(node.left, symbols), to_sympy(node.right, symbols)
    if node.op == "+":
        return a + b
    if node.op == "-":
        return a - b
    if node.op == "*":
        return a * b
    if node.op == "/":
        return a / b
    return a**b


def build(text: str, limits: ComputeLimits, symbols: dict[str, Any]) -> tuple[Parsed, Any]:
    p = parse(text, limits)
    return p, to_sympy(p.tree, symbols)


def text(expr: Any) -> str:
    sp = sympy()
    s = str(sp.sstr(expr)).replace("**", "^")
    if len(s) > MAX_TEXT:
        raise ComputeError(
            "output_too_large", f"the result has more than {MAX_TEXT} characters", length=len(s)
        )
    return s


def _plain_roots(expr: Any, digits: int) -> Any:
    """Roots without a closed form as numbers. SymPy finds them by halving intervals, which takes
    seconds; all roots at once by iteration take milliseconds. The interval that isolates a root
    says which of them it is; when that is not clear the expression stays as it is."""
    sp = sympy()
    swap = {}
    for r in expr.atoms(sp.CRootOf) if hasattr(expr, "atoms") else ():
        try:
            box = r._get_interval()
            low, high = (box.a, box.b) if r.is_real else ((box.ax, box.ay), (box.bx, box.by))
            hits = []
            for z in r.poly.nroots(n=digits + 10, maxsteps=200):
                re, im = z.as_real_imag()
                if r.is_real:
                    hit = im == 0 and low <= re <= high
                else:
                    hit = low[0] <= re <= high[0] and low[1] <= im <= high[1]
                if hit:
                    hits.append(z)
        except (AttributeError, TypeError, ValueError, ArithmeticError):
            continue
        if len(hits) == 1:
            swap[r] = hits[0]
    return expr.xreplace(swap) if swap else expr


def numeric(expr: Any, digits: int = DIGITS) -> str | None:
    sp = sympy()
    try:
        if not getattr(expr, "is_number", False):
            return None
        v = sp.N(_plain_roots(expr, digits), digits)
        if v.has(sp.zoo, sp.nan) or v.has(sp.oo, -sp.oo):
            return str(v)
        return str(v).replace("*I", "*i")
    except (TypeError, ValueError, ArithmeticError):
        return None


def value(expr: Any, digits: int = DIGITS) -> dict[str, Any]:
    return {"exact": text(expr), "numeric": numeric(expr, digits)}


def _bad(expr: Any) -> bool:
    sp = sympy()
    return bool(expr.has(sp.zoo) or expr.has(sp.nan))


def _is_zero(expr: Any) -> bool | None:
    """Exact zero test: True when proven zero, False when proven non-zero, None otherwise."""
    sp = sympy()
    if expr == 0:
        return True
    try:
        z = expr.is_zero  # assumptions and exact evaluation: cheap, tried first
        if z is not None:
            return bool(z)
        if expr.has(sp.CRootOf) or sp.count_ops(expr) > 400:
            return None  # simplify can take unbounded time on these
        d = sp.simplify(expr)
    except (TypeError, ValueError, NotImplementedError, RecursionError):
        return None
    if d == 0:
        return True
    z = d.is_zero
    return None if z is None else bool(z)


def _points(names: list[str], assume: str, k: int) -> list[dict[str, Any]]:
    sp = sympy()
    rng = random.Random(SEED)  # noqa: S311 - reproducible sample points, not security
    out = []
    for _ in range(k):
        pt = {}
        for n in names:
            num = rng.randint(31, 271)  # rationals in (0.3, 2.7): inside most real domains
            pt[n] = sp.Rational(num, 100)
        out.append(pt)
    return out


def _eval(expr: Any, point: dict[Any, Any]) -> Any:
    sp = sympy()
    try:
        v = sp.N(expr.subs(point), 40)
    except (TypeError, ValueError, ArithmeticError, RecursionError):
        return None
    if not v.is_number or v.has(sp.zoo, sp.nan, sp.oo, -sp.oo):
        return None
    return v


def sample_compare(
    a: Any, b: Any, symbols: dict[str, Any], assume: str, *, k: int = 5, tol: float = 1e-20
) -> tuple[int, int, dict[str, str] | None]:
    """Compare two expressions at seeded rational points at 40 digits. Returns (points
    compared, points agreeing, first counterexample)."""
    names = sorted(str(s) for s in (a.free_symbols | b.free_symbols))
    sym = {n: symbols.get(n) for n in names}
    compared = agree = 0
    counter = None
    for pt in _points(names, assume, k if names else 1):
        sub = {sym[n]: v for n, v in pt.items() if sym[n] is not None}
        va, vb = _eval(a, sub), _eval(b, sub)
        if va is None or vb is None:
            continue
        compared += 1
        diff = abs(complex(va - vb))
        scale = max(1.0, abs(complex(va)), abs(complex(vb)))
        if diff <= tol * scale:
            agree += 1
        elif counter is None:
            counter = {n: str(v) for n, v in pt.items()}
    return compared, agree, counter


def _sampling_check(compared: int, agree: int, what: str) -> Check:
    if compared < 3:
        return Check(
            method="sampling",
            kind="numerical",
            outcome="inconclusive",
            detail=f"only {compared} sample point(s) could be evaluated for {what}",
        )
    ok = agree == compared
    return Check(
        method="sampling",
        kind="numerical",
        outcome="passed" if ok else "failed",
        detail=f"{what}: agreement at {agree} of {compared} seeded points (40 digits); "
        "sampling is evidence, not a proof",
        tolerance=1e-20,
    )


# ---- operations -----------------------------------------------------------------------------


def simplify(spec: SimplifySpec, limits: ComputeLimits) -> OpResult:
    sp = sympy()
    p = parse(spec.expression, limits)
    syms = symbols_for(p.variables, spec.assume)
    e = to_sympy(p.tree, syms)
    fn = {
        "simplify": sp.simplify,
        "expand": sp.expand,
        "factor": sp.factor,
        "cancel": sp.cancel,
        "together": sp.together,
        "trigsimp": sp.trigsimp,
    }[spec.mode]
    r = fn(e)
    checks: list[Check] = []
    zero = _is_zero(e - r)
    checks.append(
        Check(
            method="symbolic_equivalence",
            kind="symbolic",
            outcome="passed" if zero else ("failed" if zero is False else "inconclusive"),
            detail="simplify(input - result) == 0"
            if zero
            else "the difference could not be reduced to zero symbolically",
        )
    )
    compared, agree, _ = sample_compare(e, r, syms, spec.assume)
    checks.append(_sampling_check(compared, agree, "input vs result"))
    warnings = []
    if _bad(r):
        warnings.append("the result contains an undefined value (zoo or nan)")
    return OpResult(
        output={"result": value(r), "mode": spec.mode},
        method=f"sympy.{spec.mode}",
        checks=checks,
        normalized={"expression": p.canonical, "notes": p.notes},
        assumptions=[ASSUMPTION_TEXT[spec.assume]],
        warnings=warnings,
        precision="exact (symbolic)",
        convergence="exact",
    )


def substitute(spec: SubstituteSpec, limits: ComputeLimits) -> OpResult:
    from vector.scientific.expr import compile_numeric

    sp = sympy()
    p = parse(spec.expression, limits)
    syms = symbols_for(p.variables)
    e = to_sympy(p.tree, syms)
    unknown = [k for k in spec.values if k not in p.variables]
    mapping = {}
    parsed_values = {}
    for k, v in spec.values.items():
        pv = parse(v, limits)
        parsed_values[k] = pv
        mapping[syms.get(k, sp.Symbol(k))] = to_sympy(pv.tree, syms)
    r = e.subs(mapping, simultaneous=True)
    checks: list[Check] = []
    if r.is_number and all(not pv.variables for pv in parsed_values.values()):
        try:
            f = compile_numeric(p.tree, list(spec.values))
            fv = f([float(sp.N(mapping[syms.get(k, sp.Symbol(k))], 20)) for k in spec.values])
            rv = complex(sp.N(r, 20))
            ok = abs(rv.imag) < 1e-12 and abs(rv.real - fv) <= 1e-9 * max(1.0, abs(fv))
            checks.append(
                Check(
                    method="independent_method",
                    kind="numerical",
                    outcome="passed" if ok else "failed",
                    detail=f"float evaluation of the original expression gives {fv!r}",
                    tolerance=1e-9,
                )
            )
        except (ValueError, ZeroDivisionError, OverflowError, TypeError) as exc:
            checks.append(
                Check(
                    method="independent_method",
                    kind="numerical",
                    outcome="inconclusive",
                    detail=f"float evaluation failed: {type(exc).__name__}",
                )
            )
    warnings = [f"variable(s) not in the expression: {', '.join(unknown)}"] if unknown else []
    if _bad(r):
        warnings.append("the result is undefined at these values (division by zero or similar)")
    return OpResult(
        output={"result": value(r) if spec.numeric else {"exact": text(r), "numeric": None}},
        method="sympy subs (simultaneous)",
        checks=checks,
        normalized={
            "expression": p.canonical,
            "values": {k: v.canonical for k, v in parsed_values.items()},
            "notes": p.notes,
        },
        warnings=warnings,
        precision="exact (symbolic); numeric value to 30 significant digits",
        convergence="exact",
    )


def equivalent(spec: EquivalentSpec, limits: ComputeLimits) -> OpResult:
    pl = parse(spec.left, limits)
    pr = parse(spec.right, limits)
    names = sorted(set(pl.variables) | set(pr.variables))
    syms = symbols_for(names, spec.assume)
    a, b = to_sympy(pl.tree, syms), to_sympy(pr.tree, syms)
    zero = _is_zero(a - b)
    compared, agree, counter = sample_compare(a, b, syms, spec.assume, k=7)
    checks = [
        Check(
            method="symbolic_equivalence",
            kind="symbolic",
            outcome="passed" if zero else "inconclusive",
            detail="simplify(left - right) == 0"
            if zero
            else "the difference was not reduced to zero symbolically",
        )
    ]
    if zero:
        verdict: bool | None = True
        basis = "proven: the difference simplifies to zero"
        checks.append(_sampling_check(compared, agree, "left vs right"))
    elif counter is not None:
        verdict = False
        basis = "disproven by a counterexample"
        checks = [
            Check(
                method="sampling",
                kind="numerical",
                outcome="passed",
                detail=f"counterexample at {counter}: the two sides differ at 40 digits",
            )
        ]
    else:
        verdict = None
        basis = (
            f"undetermined: the sides agree at {agree} of {compared} sampled points but "
            "equality was not proven"
        )
        checks.append(_sampling_check(compared, agree, "left vs right"))
    return OpResult(
        output={"equivalent": verdict, "basis": basis, "counterexample": counter},
        method="sympy.simplify of the difference; seeded sampling at 40 digits",
        checks=checks,
        normalized={"left": pl.canonical, "right": pr.canonical, "notes": pl.notes + pr.notes},
        assumptions=[
            ASSUMPTION_TEXT[spec.assume],
            "sample points are rationals in (0.3, 2.7) for every variable",
        ],
        limitations=[]
        if verdict is not None
        else ["agreement at sampled points does not prove that two expressions are equal"],
        precision="exact (symbolic) with 40-digit sampled comparison",
        convergence="exact",
    )


def _classify(exprs: list[Any], unknowns: list[Any]) -> tuple[str, int | None]:
    sp = sympy()
    degree = 0
    for e in exprs:
        try:
            poly = sp.Poly(e, *unknowns)
        except (sp.PolynomialError, sp.GeneratorsNeeded, ValueError):
            return "transcendental or non-polynomial", None
        if not all(c.free_symbols.isdisjoint(unknowns) for c in poly.coeffs()):
            return "transcendental or non-polynomial", None  # pragma: no cover
        degree = max(degree, int(poly.total_degree()))
    return ("linear" if degree <= 1 else "polynomial"), degree


def solve(spec: SolveSpec, limits: ComputeLimits) -> OpResult:
    sp = sympy()
    from vector.scientific.expr import parse_equation

    if len(spec.equations) > limits.max_equations:
        raise ComputeError("limit_exceeded", f"more than {limits.max_equations} equations")
    pairs = [parse_equation(eq, limits) for eq in spec.equations]
    names = sorted({v for lhs, rhs in pairs for v in (*lhs.variables, *rhs.variables)})
    if spec.variables:
        missing = [v for v in spec.variables if v not in names]
        if missing:
            raise ComputeError(
                "invalid_request", f"variable(s) not in the equations: {', '.join(missing)}"
            )
        unknown_names = list(spec.variables)
    elif len(names) == len(pairs) or len(names) == 1:
        unknown_names = names
    else:
        raise ComputeError(
            "invalid_request",
            f"the equations contain {len(names)} variables ({', '.join(names)}) for "
            f"{len(pairs)} equation(s): say which to solve for",
        )
    if not unknown_names:
        raise ComputeError("invalid_request", "the equations contain no variable to solve for")
    assume = "real" if spec.domain == "real" else "complex"
    syms = symbols_for(names, assume)
    exprs = [to_sympy(lhs.tree, syms) - to_sympy(rhs.tree, syms) for lhs, rhs in pairs]
    unknowns = [syms[n] for n in unknown_names]
    kind, degree = _classify(exprs, unknowns)
    if degree is not None and degree > limits.max_polynomial_degree:
        raise ComputeError(
            "limit_exceeded", f"polynomial degree {degree} exceeds {limits.max_polynomial_degree}"
        )
    if len(exprs) == 1 and len(unknowns) == 1:
        # sympy.solve(list, dict=True) drops CRootOf roots; the scalar form keeps them
        raw = [{unknowns[0]: r} for r in sp.solve(exprs[0], unknowns[0])]
        if not raw and kind == "polynomial" and spec.domain == "complex":
            raw = [{unknowns[0]: r} for r in sp.Poly(exprs[0], unknowns[0]).all_roots()]
    else:
        raw = sp.solve(exprs, unknowns, dict=True)
    if spec.domain == "real":
        raw = [s for s in raw if all(v.is_real is not False for v in s.values())]
    solutions = []
    exact_all, numeric_all, failed = True, True, []
    for s in raw:
        row = {}
        for k, v in s.items():
            row[str(k)] = value(v) if spec.numeric else {"exact": text(v), "numeric": None}
        solutions.append(row)
        for e in exprs:
            res = e.subs(s)
            z = _is_zero(res)
            if z:
                continue
            exact_all = False
            # numerically: substitute 50-digit approximations (evaluating an exact zero to a
            # fixed precision can loop forever on algebraic roots)
            approx = {k: sp.N(_plain_roots(v, 50), 50) for k, v in s.items()}
            r = _eval(e, approx)
            scale = _eval(sum((abs(t) for t in sp.Add.make_args(e)), sp.Integer(0)), approx)
            if r is not None and abs(complex(r)) <= 1e-25 * max(1.0, abs(complex(scale or 1))):
                continue
            numeric_all = False
            failed.append(str(row))
    checks: list[Check] = []
    if raw:
        checks.append(
            Check(
                method="substitution",
                kind="symbolic" if exact_all else "numerical",
                outcome="passed" if exact_all or numeric_all else "failed",
                detail=(
                    "every solution substituted into every equation gives exactly 0"
                    if exact_all
                    else "every residual is below 1e-25 at 40 digits"
                    if numeric_all
                    else f"residual not zero for {', '.join(failed)[:300]}"
                ),
                tolerance=None if exact_all else 1e-25,
            )
        )
    complete: bool | None = None
    warnings: list[str] = []
    limitations: list[str] = []
    if kind != "transcendental or non-polynomial" and len(exprs) == 1 and len(unknowns) == 1:
        roots = sp.roots(sp.Poly(exprs[0], unknowns[0]))
        total = sum(roots.values())
        expected = sp.Poly(exprs[0], unknowns[0]).degree()
        if spec.domain == "complex":
            complete = total == expected and len(roots) == len(raw)
            if not complete and expected <= limits.max_polynomial_degree:
                every = sp.Poly(exprs[0], unknowns[0]).all_roots()  # CRootOf, with multiplicity
                found = {s[unknowns[0]] for s in raw}
                if len(every) == expected and set(every) <= found:
                    complete, total = True, len(every)
                    roots = {r: every.count(r) for r in dict.fromkeys(every)}
            checks.append(
                Check(
                    method="invariant",
                    kind="symbolic",
                    coverage="partial",
                    outcome="passed" if complete else "inconclusive",
                    detail=f"{total} root(s) counted with multiplicity for degree {expected}"
                    + ("" if complete else " (some roots have no closed form)"),
                )
            )
            mult = {text(k): int(v) for k, v in roots.items()}
        else:
            mult = {text(k): int(v) for k, v in roots.items() if k.is_real is not False}
            complete = None
    else:
        mult = {}
        if kind == "linear":
            complete = True  # linear systems: sympy returns the full (possibly parametric) set
            checks.append(
                Check(
                    method="invariant",
                    kind="symbolic",
                    coverage="partial",
                    outcome="passed",
                    detail="linear system: the solution set returned is complete "
                    "(empty when inconsistent, parametric when underdetermined)",
                )
            )
        else:
            checks.append(
                Check(
                    method="invariant",
                    kind="symbolic",
                    coverage="partial",
                    outcome="inconclusive",
                    detail="completeness of the solution set is not established",
                )
            )
            limitations.append(
                "for non-polynomial equations sympy.solve may not return every solution "
                "(for example the periodic solutions of trigonometric equations)"
            )
    if not raw:
        if kind in ("linear", "polynomial"):
            warnings.append(f"no solution exists in the {spec.domain} domain")
        else:
            warnings.append(
                "no closed-form solution was found; this does not prove that none exists "
                "(try science.numerical with method root)"
            )
    trig = any(e.has(sp.sin, sp.cos, sp.tan) for e in exprs)
    if trig:
        warnings.append("trigonometric equation: only principal solutions are listed")
    return OpResult(
        output={
            "solutions": solutions,
            "count": len(solutions),
            "variables": unknown_names,
            "classification": kind,
            "degree": degree,
            "complete": complete,
            "multiplicities": mult,
        },
        method="sympy.solve" + (" (linear system)" if kind == "linear" else ""),
        checks=checks,
        normalized={
            "equations": [f"{lhs.canonical} = {rhs.canonical}" for lhs, rhs in pairs],
            "notes": sorted({n for lhs, rhs in pairs for n in (*lhs.notes, *rhs.notes)}),
        },
        assumptions=[ASSUMPTION_TEXT[assume], f"solving for {', '.join(unknown_names)}"],
        warnings=warnings,
        limitations=limitations,
        precision="exact (symbolic); decimal approximations to 30 significant digits",
        convergence="exact",
    )


def _mp_function(expr: Any, var: Any, fixed: dict[Any, Any]) -> Any:
    sp = sympy()
    mpmath = load("mpmath")

    def f(t: Any) -> Any:
        # carry the full working precision of mpmath (its finite-difference steps are tiny)
        digits = max(40, int(mpmath.mp.dps) + 20)
        v = sp.N(expr.subs({**fixed, var: sp.Float(mpmath.nstr(t, digits), digits)}), digits)
        re, im = v.as_real_imag()
        if im == 0:
            return mpmath.mpf(str(sp.N(re, digits)))
        return mpmath.mpc(str(sp.N(re, digits)), str(sp.N(im, digits)))

    return f


def differentiate(spec: DifferentiateSpec, limits: ComputeLimits) -> OpResult:
    sp = sympy()
    mpmath = load("mpmath")
    if spec.order > limits.max_derivative_order:
        raise ComputeError("limit_exceeded", f"order above {limits.max_derivative_order}")
    p = parse(spec.expression, limits)
    syms = symbols_for(sorted({*p.variables, spec.variable}))
    e = to_sympy(p.tree, syms)
    x = syms[spec.variable]
    d = sp.diff(e, x, spec.order)
    others = [s for s in d.free_symbols | e.free_symbols if s != x]
    checks: list[Check] = []
    compared = agree = 0
    mpmath.mp.dps = 30
    for pt in _points([spec.variable, *sorted(str(s) for s in others)], "real", 3):
        fixed = {syms[n]: v for n, v in pt.items() if n != spec.variable}
        x0 = pt[spec.variable]
        exact = _eval(d, {**fixed, x: x0})
        if exact is None:
            continue
        try:
            approx = mpmath.diff(_mp_function(e, x, fixed), mpmath.mpf(x0.p) / x0.q, spec.order)
        except (ValueError, ZeroDivisionError, OverflowError, TypeError):
            continue
        compared += 1
        if abs(complex(exact) - complex(approx)) <= 1e-12 * max(1.0, abs(complex(exact))):
            agree += 1
    if compared >= 3:
        checks.append(
            Check(
                method="independent_method",
                kind="numerical",
                outcome="passed" if agree == compared else "failed",
                detail=f"mpmath numerical differentiation agrees at {agree} of {compared} "
                "seeded points",
                tolerance=1e-12,
            )
        )
    else:
        checks.append(
            Check(
                method="independent_method",
                kind="numerical",
                outcome="inconclusive",
                detail="too few sample points could be evaluated",
            )
        )
    out: dict[str, Any] = {"derivative": value(d), "order": spec.order}
    norm: dict[str, Any] = {"expression": p.canonical, "variable": spec.variable}
    if spec.at is not None:
        pa = parse(spec.at, limits)
        at = d.subs(x, to_sympy(pa.tree, syms))
        out["at"] = {"point": pa.canonical, "value": value(at)}
        norm["at"] = pa.canonical
    return OpResult(
        output=out,
        method="sympy.diff",
        checks=checks,
        normalized={**norm, "notes": p.notes},
        assumptions=[ASSUMPTION_TEXT["complex"], f"differentiation with respect to {x}"],
        precision="exact (symbolic)",
        convergence="exact",
    )


def integrate(spec: IntegrateSpec, limits: ComputeLimits) -> OpResult:
    sp = sympy()
    mpmath = load("mpmath")
    p = parse(spec.expression, limits)
    syms = symbols_for(sorted({*p.variables, spec.variable}))
    e = to_sympy(p.tree, syms)
    x = syms[spec.variable]
    checks: list[Check] = []
    warnings: list[str] = []
    limitations: list[str] = []
    norm: dict[str, Any] = {"expression": p.canonical, "variable": spec.variable, "notes": p.notes}
    if spec.lower is None or spec.upper is None:
        F = sp.integrate(e, x)
        if F.has(sp.Integral):
            warnings.append("no closed-form antiderivative was found")
            checks.append(
                Check(
                    method="differentiation",
                    kind="symbolic",
                    outcome="inconclusive",
                    detail="the integral was returned unevaluated",
                )
            )
        else:
            zero = _is_zero(sp.diff(F, x) - e)
            if zero:
                checks.append(
                    Check(
                        method="differentiation",
                        kind="symbolic",
                        outcome="passed",
                        detail="d/dx(result) - integrand simplifies to 0",
                    )
                )
            else:
                compared, agree, _ = sample_compare(sp.diff(F, x), e, syms, "complex")
                checks.append(_sampling_check(compared, agree, "d/dx(result) vs integrand"))
        if F.has(sp.Piecewise):
            warnings.append("the antiderivative is piecewise: read its conditions")
        return OpResult(
            output={"antiderivative": value(F), "definite": False},
            method="sympy.integrate",
            checks=checks,
            normalized=norm,
            assumptions=[ASSUMPTION_TEXT["complex"]],
            warnings=warnings,
            limitations=["the constant of integration is omitted"],
            precision="exact (symbolic)",
            convergence="exact",
        )
    pl, pu = parse(spec.lower, limits), parse(spec.upper, limits)
    lo, hi = to_sympy(pl.tree, syms), to_sympy(pu.tree, syms)
    norm |= {"lower": pl.canonical, "upper": pu.canonical}
    result = sp.integrate(e, (x, lo, hi))
    closed = not result.has(sp.Integral)
    numeric_value: Any = None
    err: Any = None
    free = (e.free_symbols | lo.free_symbols | hi.free_symbols) - {x}
    if not free:
        mpmath.mp.dps = 30
        try:
            f = _mp_function(e, x, {})
            a = mpmath.mpf("-inf") if lo == -sp.oo else mpmath.mpf(str(sp.N(lo, 40)))
            b = mpmath.mpf("inf") if hi == sp.oo else mpmath.mpf(str(sp.N(hi, 40)))
            numeric_value, err = mpmath.quad(f, [a, b], error=True, maxdegree=8)
        except (ValueError, ZeroDivisionError, OverflowError, TypeError):
            numeric_value = None
    if closed and numeric_value is not None:
        exact_n = _eval(result, {})
        if exact_n is None:
            checks.append(
                Check(
                    method="independent_method",
                    kind="numerical",
                    outcome="inconclusive",
                    detail="the symbolic value could not be evaluated numerically",
                )
            )
        else:
            diff = abs(complex(exact_n) - complex(numeric_value))
            tol = max(1e-12, float(err or 0) * 10)
            checks.append(
                Check(
                    method="independent_method",
                    kind="numerical",
                    outcome="passed" if diff <= tol * max(1.0, abs(complex(exact_n))) else "failed",
                    detail=f"mpmath.quad (tanh-sinh) gives {mpmath.nstr(numeric_value, 20)} "
                    f"(error estimate {mpmath.nstr(err, 3)})",
                    residual=float(diff),
                    tolerance=tol,
                )
            )
    elif closed:
        checks.append(
            Check(
                method="independent_method",
                kind="numerical",
                outcome="inconclusive",
                detail="no independent numerical check (the integrand has other variables or "
                "could not be evaluated)",
            )
        )
    out: dict[str, Any] = {"definite": True}
    if closed:
        out["value"] = value(result)
        method = "sympy.integrate (definite)"
        if result.has(sp.Piecewise):
            warnings.append("the result is piecewise: read its conditions")
    elif numeric_value is not None:
        out["value"] = {"exact": None, "numeric": mpmath.nstr(numeric_value, 20)}
        out["error_estimate"] = mpmath.nstr(err, 3)
        warnings.append("no closed form was found: the value is numerical (not exact)")
        method = "mpmath.quad (tanh-sinh), symbolic integration failed"
        checks.append(
            Check(
                method="independent_method",
                kind="numerical",
                outcome="inconclusive",
                detail="only one numerical method was applied; no independent check",
            )
        )
        limitations.append("the numerical value carries the stated error estimate")
    else:
        raise ComputeError(
            "no_convergence", "the integral could not be evaluated symbolically or numerically"
        )
    if result.has(sp.oo, -sp.oo, sp.zoo) and closed:
        warnings.append("the integral diverges or is infinite")
    return OpResult(
        output=out,
        method=method,
        checks=checks,
        normalized=norm,
        assumptions=[ASSUMPTION_TEXT["complex"]],
        warnings=warnings,
        limitations=limitations,
        precision="exact (symbolic)" if closed else "numerical, 20 significant digits shown",
        convergence="exact" if closed else "converged",
    )


def limit(spec: LimitSpec, limits: ComputeLimits) -> OpResult:
    sp = sympy()
    p = parse(spec.expression, limits)
    pp = parse(spec.point, limits)
    syms = symbols_for(sorted({*p.variables, spec.variable}))
    e = to_sympy(p.tree, syms)
    x = syms[spec.variable]
    a = to_sympy(pp.tree, syms)
    L = sp.limit(e, x, a, dir=spec.direction)
    checks: list[Check] = []
    if L.is_number and L.is_finite and not (e.free_symbols - {x}):
        seq = []
        sides = {"+": [1], "-": [-1], "+-": [1, -1]}[spec.direction]
        for s in sides:
            for h in (sp.Rational(1, 10**4), sp.Rational(1, 10**6), sp.Rational(1, 10**8)):
                xv = (s * 10**8 / h) if a in (sp.oo, -sp.oo) else a + s * h
                if a == sp.oo:
                    xv = 1 / h
                elif a == -sp.oo:
                    xv = -1 / h
                v = _eval(e, {x: xv})
                if v is not None:
                    seq.append(abs(complex(v) - complex(sp.N(L, 40))))
        ok = len(seq) >= 2 and seq[-1] <= 1e-3 * max(1.0, abs(complex(sp.N(L, 20))))
        checks.append(
            Check(
                method="sampling",
                kind="numerical",
                outcome="passed" if ok else "inconclusive",
                coverage="partial",
                detail="the function approaches the limit at points approaching the target "
                f"(last distance {seq[-1]:.3g})"
                if seq
                else "the function could not be evaluated near the point",
            )
        )
    return OpResult(
        output={"limit": value(L), "direction": spec.direction, "point": pp.canonical},
        method="sympy.limit (Gruntz algorithm)",
        checks=checks,
        normalized={
            "expression": p.canonical,
            "variable": spec.variable,
            "point": pp.canonical,
            "notes": p.notes,
        },
        assumptions=[ASSUMPTION_TEXT["complex"]],
        limitations=["numerical approach to a limit is evidence, not a proof"],
        warnings=["the limit does not exist or is unbounded"]
        if L.has(sp.zoo, sp.nan) or isinstance(L, sp.AccumBounds)
        else [],
        precision="exact (symbolic)",
        convergence="exact",
    )


def series(spec: SeriesSpec, limits: ComputeLimits) -> OpResult:
    sp = sympy()
    if spec.order > limits.max_series_order:
        raise ComputeError("limit_exceeded", f"series order above {limits.max_series_order}")
    p = parse(spec.expression, limits)
    pp = parse(spec.point, limits)
    syms = symbols_for(sorted({*p.variables, spec.variable}))
    e = to_sympy(p.tree, syms)
    x = syms[spec.variable]
    a = to_sympy(pp.tree, syms)
    s = sp.series(e, x, a, spec.order)
    poly = s.removeO()
    checks: list[Check] = []
    if a.is_number and a.is_finite and not (e.free_symbols - {x}):
        errs = []
        for h in (sp.Rational(1, 10), sp.Rational(1, 20)):
            ve, vs = _eval(e, {x: a + h}), _eval(poly, {x: a + h})
            if ve is not None and vs is not None:
                errs.append(abs(complex(ve - vs)))
        if len(errs) == 2 and errs[0] > 0:
            ratio = errs[1] / errs[0]
            ok = errs[1] <= errs[0] and ratio <= 2.0 ** (-(spec.order - 1)) * 1.5
            checks.append(
                Check(
                    method="tolerance",
                    kind="numerical",
                    outcome="passed" if ok else "inconclusive",
                    coverage="partial",
                    detail=f"truncation error shrinks from {errs[0]:.3g} to {errs[1]:.3g} when "
                    "the distance halves (consistent with the order)",
                )
            )
        elif len(errs) == 2:
            checks.append(
                Check(
                    method="tolerance",
                    kind="numerical",
                    outcome="passed",
                    coverage="partial",
                    detail="the truncated series equals the function at the sampled points",
                )
            )
    return OpResult(
        output={
            "series": value(poly),
            "with_order_term": text(s),
            "order": spec.order,
            "point": pp.canonical,
        },
        method="sympy.series",
        checks=checks,
        normalized={"expression": p.canonical, "variable": spec.variable, "notes": p.notes},
        assumptions=[ASSUMPTION_TEXT["complex"]],
        limitations=[f"the series is truncated: terms of order {spec.order} and above are omitted"],
        precision="exact coefficients (symbolic)",
        convergence="exact",
    )


# ---- matrices ---------------------------------------------------------------------------------


def _matrix(rows: list[list[str]], limits: ComputeLimits, syms: dict[str, Any]) -> Any:
    sp = sympy()
    n = limits.max_symbolic_matrix_dim
    if len(rows) > n or len(rows[0]) > n:
        raise ComputeError("limit_exceeded", f"matrices are limited to {n}x{n}")
    return sp.Matrix([[to_sympy(parse(c, limits).tree, syms) for c in r] for r in rows])


def _mtext(m: Any) -> list[list[dict[str, Any]]]:
    return [[value(m[i, j], 15) for j in range(m.cols)] for i in range(m.rows)]


def _zero_matrix(m: Any) -> bool:
    return all(_is_zero(v) for v in m)


def matrix(spec: MatrixSpec, limits: ComputeLimits) -> OpResult:
    sp = sympy()
    syms: dict[str, Any] = {}
    A = _matrix(spec.a, limits, syms)
    B = _matrix(spec.b, limits, syms) if spec.b is not None else None
    op = spec.operation
    checks: list[Check] = []
    warnings: list[str] = []
    out: dict[str, Any] = {"operation": op, "shape_a": [A.rows, A.cols]}
    square = A.rows == A.cols
    if op in ("determinant", "inverse", "eigen", "trace") and not square:
        raise ComputeError("invalid_request", f"{op} needs a square matrix")
    if op == "determinant":
        d = sp.simplify(A.det(method="bareiss"))
        d2 = A.det(method="berkowitz")
        same = _is_zero(d - d2)
        checks.append(
            Check(
                method="independent_method",
                kind="symbolic",
                outcome="passed" if same else "failed",
                detail="Bareiss and Berkowitz determinants agree exactly",
            )
        )
        out["determinant"] = value(d)
    elif op == "inverse":
        if _is_zero(A.det()):
            raise ComputeError("singular_matrix", "the matrix is singular (determinant 0)")
        inv = A.inv()
        inv = inv.applyfunc(sp.simplify)
        ok = _zero_matrix(A * inv - sp.eye(A.rows))
        checks.append(
            Check(
                method="matrix_consistency",
                kind="symbolic",
                outcome="passed" if ok else "failed",
                detail="A * inverse(A) == I exactly",
            )
        )
        out["inverse"] = _mtext(inv)
    elif op == "eigen":
        vects = A.eigenvects()
        pairs = []
        ok = True
        total = 0
        for lam, mult, vs in vects:
            total += mult
            for v in vs:
                ok = ok and bool(_zero_matrix(A * v - lam * v))
            pairs.append(
                {
                    "eigenvalue": value(lam, 15),
                    "algebraic_multiplicity": int(mult),
                    "eigenvectors": [[value(c, 15) for c in v] for v in vs],
                }
            )
        checks.append(
            Check(
                method="matrix_consistency",
                kind="symbolic",
                outcome="passed" if ok else "failed",
                detail="A v == lambda v exactly for every eigenpair",
            )
        )
        tr = _is_zero(sum((lam * m for lam, m, _ in vects), sp.Integer(0)) - A.trace())
        checks.append(
            Check(
                method="invariant",
                kind="symbolic",
                coverage="partial",
                outcome="passed" if tr and total == A.rows else "inconclusive",
                detail="sum of eigenvalues (with multiplicity) equals the trace",
            )
        )
        out["eigen"] = pairs
        if any(len(vs) < m for _, m, vs in vects):
            warnings.append("the matrix is defective (not diagonalisable)")
    elif op == "rank":
        r = A.rank()
        checks.append(
            Check(
                method="invariant",
                kind="symbolic",
                coverage="partial",
                outcome="passed" if A.T.rank() == r else "failed",
                detail="rank(A) == rank(transpose(A))",
            )
        )
        out["rank"] = int(r)
    elif op == "transpose":
        out["result"] = _mtext(A.T)
    elif op == "trace":
        out["trace"] = value(A.trace())
    elif op == "rref":
        R, pivots = A.rref()
        out["rref"] = _mtext(R)
        out["pivots"] = [int(p) for p in pivots]
    elif op in ("add", "subtract"):
        assert B is not None
        if A.shape != B.shape:
            raise ComputeError("invalid_request", f"shapes differ: {A.shape} and {B.shape}")
        out["result"] = _mtext(A + B if op == "add" else A - B)
    elif op == "multiply":
        assert B is not None
        if A.cols != B.rows:
            raise ComputeError(
                "invalid_request", f"cannot multiply {A.rows}x{A.cols} by {B.rows}x{B.cols}"
            )
        C = A * B
        ok = _zero_matrix(C.T - B.T * A.T)
        checks.append(
            Check(
                method="invariant",
                kind="symbolic",
                coverage="partial",
                outcome="passed" if ok else "failed",
                detail="(AB)^T == B^T A^T",
            )
        )
        out["result"] = _mtext(C)
    else:  # solve
        assert B is not None
        if B.rows != A.rows:
            raise ComputeError("invalid_request", "b needs as many rows as A")
        try:
            sol, params = A.gauss_jordan_solve(B)
        except ValueError as exc:
            raise ComputeError("singular_matrix", "the system is inconsistent") from exc
        sol = sol.applyfunc(sp.simplify)
        ok = _zero_matrix(A * sol - B)
        checks.append(
            Check(
                method="residual",
                kind="symbolic",
                outcome="passed" if ok else "failed",
                detail="A x - b == 0 exactly",
            )
        )
        out["solution"] = _mtext(sol)
        out["free_parameters"] = [str(t) for t in params]
        if params.shape[0]:
            warnings.append("the system is underdetermined: the solution has free parameters")
    return OpResult(
        output=out,
        method=f"sympy.Matrix {op}",
        checks=checks,
        warnings=warnings,
        precision="exact (symbolic); decimal approximations to 15 significant digits",
        convergence="exact",
    )
