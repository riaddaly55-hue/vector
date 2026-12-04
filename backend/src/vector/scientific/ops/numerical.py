"""Floating-point numerical methods (NumPy and SciPy).

Every result states its method, an error estimate or residual, and convergence status; a
numerical result is never labelled exact. Functions of variables are compiled from validated
expression trees into closures over the ``math`` module (``expr.compile_numeric``): no
``eval``, ``exec`` or ``lambdify``. Iteration counts, array sizes and matrix dimensions are
bounded by ``ComputeLimits``.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from typing import Any

from vector.scientific.errors import ComputeError
from vector.scientific.expr import Parsed, compile_numeric, parse
from vector.scientific.limits import ComputeLimits
from vector.scientific.ops import OpResult, load
from vector.scientific.specs import NumericalSpec
from vector.scientific.verify import Check, close

FLOAT = "IEEE 754 double precision (about 15-16 significant digits)"


def _safe(f: Callable[[Sequence[float]], float]) -> Callable[[Sequence[float]], float]:
    def g(x: Sequence[float]) -> float:
        try:
            v = f(x)
        except ZeroDivisionError as exc:
            raise ComputeError("numerical_error", "division by zero during evaluation") from exc
        except OverflowError as exc:
            raise ComputeError("numerical_error", "overflow during evaluation") from exc
        except ValueError as exc:
            raise ComputeError(
                "numerical_error", f"outside the function's domain: {exc}"[:300]
            ) from exc
        if math.isnan(v):
            raise ComputeError("numerical_error", "the function evaluated to NaN")
        return v

    return g


def _function(spec: NumericalSpec, limits: ComputeLimits) -> tuple[Parsed, Any]:
    assert spec.expression is not None
    p = parse(spec.expression, limits)
    extra = [v for v in p.variables if v not in spec.variables]
    if extra:
        raise ComputeError(
            "invalid_request",
            f"the expression uses {', '.join(extra)}, which is not among variables "
            f"{spec.variables}",
        )
    return p, _safe(compile_numeric(p.tree, spec.variables))


def _f1(f: Callable[[Sequence[float]], float]) -> Callable[[float], float]:
    return lambda t: f((t,))


def _high_precision(p: Parsed, values: dict[str, float]) -> float | None:
    """Independent evaluation at 40 digits with SymPy/mpmath when installed."""
    try:
        from vector.scientific.availability import installed
        from vector.scientific.ops.symbolic import symbols_for, sympy, to_sympy

        if not installed("sympy"):
            return None
        sp = sympy()
        syms = symbols_for(list(values))
        e = to_sympy(p.tree, syms)
        v = sp.N(e.subs({syms[k]: sp.Float(repr(x), 40) for k, x in values.items()}), 40)
        if not v.is_real:
            return None
        return float(v)
    except (ComputeError, TypeError, ValueError, ArithmeticError):
        return None


def _ridders(
    f: Callable[[float], float], x: float, h: float, ntab: int = 10
) -> tuple[float, float]:
    """Ridders' extrapolated central difference: (derivative, error estimate)."""
    con, big = 1.4, float("inf")
    a = [[0.0] * ntab for _ in range(ntab)]
    a[0][0] = (f(x + h) - f(x - h)) / (2 * h)
    best, err = a[0][0], big
    for i in range(1, ntab):
        h /= con
        a[0][i] = (f(x + h) - f(x - h)) / (2 * h)
        fac = con * con
        for j in range(1, i + 1):
            a[j][i] = (a[j - 1][i] * fac - a[j - 1][i - 1]) / (fac - 1)
            fac *= con * con
            errt = max(abs(a[j][i] - a[j - 1][i]), abs(a[j][i] - a[j - 1][i - 1]))
            if errt <= err:
                err, best = errt, a[j][i]
        if abs(a[i][i] - a[i - 1][i - 1]) >= 2 * err:
            break
    return best, err


def evaluate(spec: NumericalSpec, limits: ComputeLimits) -> OpResult:
    p, f = _function(spec, limits)
    values = spec.values or {}
    missing = [v for v in p.variables if v not in values]
    if missing:
        raise ComputeError("invalid_request", f"no value for {', '.join(missing)}")
    x = [values.get(v, 0.0) for v in spec.variables]
    result = f(x)
    checks = []
    hp = _high_precision(p, {v: values[v] for v in p.variables})
    if hp is not None:
        ok = close(result, hp, 1e-9)
        checks.append(
            Check(
                method="independent_method",
                kind="numerical",
                outcome="passed" if ok else "failed",
                detail=f"40-digit evaluation gives {hp!r}",
                residual=abs(result - hp),
                tolerance=1e-9,
            )
        )
    return OpResult(
        output={"value": result},
        method="compiled expression, double precision",
        checks=checks,
        normalized={"expression": p.canonical, "notes": p.notes},
        precision=FLOAT,
        convergence="not_applicable",
        limitations=[] if hp is not None else ["no independent evaluation (SymPy not installed)"],
    )


def root(spec: NumericalSpec, limits: ComputeLimits) -> OpResult:
    optimize = load("scipy.optimize")
    if len(spec.variables) != 1:
        raise ComputeError("invalid_request", "root finding works on one variable")
    p, f = _function(spec, limits)
    g = _f1(f)
    warnings: list[str] = []
    if spec.bracket is not None:
        a, b = spec.bracket
        fa, fb = g(a), g(b)
        if fa == 0 or fb == 0:
            x, converged, iters = (a if fa == 0 else b), True, 0
        elif fa * fb > 0:
            raise ComputeError(
                "invalid_request",
                f"f(a) and f(b) have the same sign ({fa:.3g}, {fb:.3g}): the bracket does not "
                "contain a sign change",
            )
        else:
            x, r = optimize.brentq(
                g,
                a,
                b,
                xtol=spec.tolerance,
                maxiter=limits.max_iterations,
                full_output=True,
                disp=False,
            )
            converged, iters = bool(r.converged), int(r.iterations)
        method = "Brent's method (scipy.optimize.brentq) on a sign-change bracket"
    else:
        assert spec.x0 is not None
        x, r = optimize.newton(
            g,
            spec.x0[0],
            tol=spec.tolerance,
            maxiter=limits.max_iterations,
            full_output=True,
            disp=False,
        )
        converged, iters = bool(r.converged), int(r.iterations)
        method = "secant method (scipy.optimize.newton without derivative) from x0"
        warnings.append("an open method from a start point finds one root, not all of them")
    x = float(x)
    if not converged:
        warnings.append(f"did not converge within {limits.max_iterations} iterations")
    fx = g(x)
    scale = max(1.0, abs(x))
    h = max(spec.tolerance * 10, 1e-12) * scale
    checks = [
        Check(
            method="residual",
            kind="numerical",
            outcome="passed"
            if abs(fx) <= 1e-8 * max(1.0, abs(g(x + h)) + abs(g(x - h))) or abs(fx) <= 1e-12
            else "failed",
            detail=f"|f(root)| = {abs(fx):.3g}",
            residual=abs(fx),
            tolerance=1e-8,
        )
    ]
    left, right = g(x - h), g(x + h)
    sign_change = left * right <= 0
    checks.append(
        Check(
            method="invariant",
            kind="numerical",
            outcome="passed" if sign_change else "inconclusive",
            coverage="partial",
            detail="f changes sign across root ± h"
            if sign_change
            else "no sign change across root ± h (a double root, or not a root)",
        )
    )
    return OpResult(
        output={"root": x, "f_at_root": fx, "iterations": iters},
        method=method,
        checks=checks,
        normalized={"expression": p.canonical, "notes": p.notes},
        warnings=warnings,
        precision=f"absolute tolerance {spec.tolerance:g} on x; {FLOAT}",
        convergence="converged" if converged else "not_converged",
    )


def integrate(spec: NumericalSpec, limits: ComputeLimits) -> OpResult:
    integrate_mod = load("scipy.integrate")
    np = load("numpy")
    p, f = _function(spec, limits)
    g = _f1(f)
    assert spec.lower is not None and spec.upper is not None
    lo, hi = spec.lower, spec.upper
    out = integrate_mod.quad(
        g,
        lo,
        hi,
        epsabs=spec.tolerance,
        epsrel=max(spec.tolerance, 1e-12),
        limit=min(200, limits.max_iterations),
        full_output=1,
    )
    val, abserr = float(out[0]), float(out[1])
    warnings: list[str] = []
    converged = len(out) < 4
    if not converged:
        warnings.append(f"QUADPACK warning: {str(out[3]).strip()[:300]}")
    # independent method: 64-point Gauss-Legendre on [lo, hi]
    nodes, weights = np.polynomial.legendre.leggauss(64)
    mid, half = (hi + lo) / 2, (hi - lo) / 2
    gl = float(sum(w * g(mid + half * t) for t, w in zip(nodes, weights, strict=True)) * half)
    tol = max(10 * abserr, 1e-8 * max(1.0, abs(val)))
    ok = abs(gl - val) <= tol
    checks = [
        Check(
            method="independent_method",
            kind="numerical",
            outcome="passed" if ok else "inconclusive",
            detail=f"64-point Gauss-Legendre gives {gl!r}"
            + ("" if ok else " (disagrees: the integrand may be singular or oscillatory)"),
            residual=abs(gl - val),
            tolerance=tol,
        )
    ]
    if not ok:
        warnings.append("the two numerical methods disagree beyond the error estimate")
    return OpResult(
        output={"value": val, "error_estimate": abserr},
        method="adaptive Gauss-Kronrod quadrature (scipy.integrate.quad, QUADPACK)",
        checks=checks,
        normalized={"expression": p.canonical, "lower": lo, "upper": hi, "notes": p.notes},
        warnings=warnings,
        precision=f"estimated absolute error {abserr:.3g}; {FLOAT}",
        convergence="converged" if converged else "not_converged",
    )


def differentiate(spec: NumericalSpec, limits: ComputeLimits) -> OpResult:
    p, f = _function(spec, limits)
    g = _f1(f)
    assert spec.point is not None
    x = spec.point
    h = 0.1 * max(1.0, abs(x))
    d, err = _ridders(g, x, h)
    checks: list[Check] = []
    exact = None
    try:
        from vector.scientific.availability import installed

        if installed("sympy"):
            from vector.scientific.ops.symbolic import symbols_for, sympy, to_sympy

            sp = sympy()
            syms = symbols_for(spec.variables)
            e = to_sympy(p.tree, syms)
            v = sp.N(
                sp.diff(e, syms[spec.variables[0]]).subs(
                    syms[spec.variables[0]], sp.Float(repr(x), 40)
                ),
                30,
            )
            exact = float(v) if v.is_real else None
    except (TypeError, ValueError, ArithmeticError):
        exact = None
    if exact is not None:
        tol = max(10 * err, 1e-7 * max(1.0, abs(exact)))
        checks.append(
            Check(
                method="independent_method",
                kind="numerical",
                outcome="passed" if abs(d - exact) <= tol else "failed",
                detail=f"symbolic derivative evaluated at the point gives {exact!r}",
                residual=abs(d - exact),
                tolerance=tol,
            )
        )
    else:
        five = (-g(x + 2 * h / 8) + 8 * g(x + h / 8) - 8 * g(x - h / 8) + g(x - 2 * h / 8)) / (
            12 * h / 8
        )
        tol = max(100 * err, 1e-5 * max(1.0, abs(d)))
        checks.append(
            Check(
                method="independent_method",
                kind="numerical",
                outcome="passed" if abs(five - d) <= tol else "inconclusive",
                detail=f"five-point stencil gives {five!r}",
                residual=abs(five - d),
                tolerance=tol,
            )
        )
    return OpResult(
        output={"derivative": d, "error_estimate": err, "point": x},
        method="Ridders' extrapolated central differences",
        checks=checks,
        normalized={"expression": p.canonical, "notes": p.notes},
        precision=f"estimated error {err:.3g}; {FLOAT}",
        convergence="converged",
        limitations=["finite differences assume the function is smooth near the point"],
    )


def minimize(spec: NumericalSpec, limits: ComputeLimits) -> OpResult:
    optimize = load("scipy.optimize")
    np = load("numpy")
    p, f = _function(spec, limits)
    warnings: list[str] = []
    n = len(spec.variables)
    if n == 1 and spec.x0 is None:
        assert spec.lower is not None and spec.upper is not None
        r = optimize.minimize_scalar(
            _f1(f),
            bounds=(spec.lower, spec.upper),
            method="bounded",
            options={"maxiter": limits.max_iterations, "xatol": spec.tolerance},
        )
        x = [float(r.x)]
        method = "bounded Brent minimisation (scipy.optimize.minimize_scalar)"
    else:
        x0 = list(spec.x0 or [])
        if len(x0) != n:
            raise ComputeError("invalid_request", f"x0 needs {n} value(s)")
        bounds = (
            [(spec.lower, spec.upper)] * n
            if spec.lower is not None and spec.upper is not None
            else None
        )
        r = optimize.minimize(
            lambda v: f([float(t) for t in v]),
            np.array(x0, dtype=float),
            method="Nelder-Mead",
            bounds=bounds,
            options={
                "maxiter": limits.max_iterations,
                "xatol": spec.tolerance,
                "fatol": spec.tolerance,
            },
        )
        x = [float(t) for t in np.atleast_1d(r.x)]
        method = "Nelder-Mead simplex (scipy.optimize.minimize)"
    converged = bool(r.success)
    if not converged:
        warnings.append(f"optimiser did not report success: {str(r.message)[:200]}")
    fx = f(x)
    # local optimality check: no neighbour within a small step is lower
    worse = 0
    for i in range(n):
        for s in (-1, 1):
            y = list(x)
            y[i] += s * 1e-4 * max(1.0, abs(x[i]))
            bounded = spec.lower is not None and spec.upper is not None
            if bounded and not spec.lower <= y[i] <= spec.upper:  # type: ignore[operator]
                continue
            try:
                if f(y) < fx - 1e-9 * max(1.0, abs(fx)):
                    worse += 1
            except ComputeError:
                continue
    if (
        spec.lower is not None
        and spec.upper is not None
        and any(min(abs(v - spec.lower), abs(v - spec.upper)) <= 1e-6 * max(1.0, abs(v)) for v in x)
    ):
        warnings.append("the minimum lies on the boundary of the search interval")
    checks = [
        Check(
            method="invariant",
            kind="numerical",
            outcome="passed" if worse == 0 else "failed",
            coverage="partial",
            detail="no neighbouring point (step 1e-4) has a lower value: local minimum only"
            if worse == 0
            else f"{worse} neighbouring point(s) have a lower value",
        )
    ]
    return OpResult(
        output={
            "minimum_at": dict(zip(spec.variables, x, strict=True)),
            "value": fx,
            "iterations": int(getattr(r, "nit", 0) or 0),
        },
        method=method,
        checks=checks,
        normalized={"expression": p.canonical, "notes": p.notes},
        warnings=warnings,
        limitations=["a local optimiser does not establish a global minimum"],
        precision=f"tolerance {spec.tolerance:g}; {FLOAT}",
        convergence="converged" if converged else "not_converged",
    )


def linear_system(spec: NumericalSpec, limits: ComputeLimits) -> OpResult:
    np = load("numpy")
    assert spec.matrix is not None and spec.rhs is not None
    n = len(spec.matrix)
    if n > limits.max_matrix_dim:
        raise ComputeError("limit_exceeded", f"matrices are limited to {limits.max_matrix_dim}")
    if any(len(r) != n for r in spec.matrix) or len(spec.rhs) != n:
        raise ComputeError("invalid_request", "A must be square and b must match its size")
    A = np.array(spec.matrix, dtype=float)
    b = np.array(spec.rhs, dtype=float)
    cond = float(np.linalg.cond(A))
    eps = float(np.finfo(float).eps)
    if not math.isfinite(cond) or cond > 1 / eps:
        raise ComputeError(
            "singular_matrix", f"the matrix is singular or numerically singular (κ ≈ {cond:.3g})"
        )
    x = np.linalg.solve(A, b)
    residual = float(np.linalg.norm(A @ x - b))
    rel = residual / (
        float(np.linalg.norm(A)) * float(np.linalg.norm(x)) + float(np.linalg.norm(b)) or 1.0
    )
    x2 = np.linalg.lstsq(A, b, rcond=None)[0]
    agree = float(np.linalg.norm(x - x2)) <= 1e3 * eps * cond * max(1.0, float(np.linalg.norm(x)))
    warnings = []
    if cond > 1e8:
        warnings.append(
            f"ill-conditioned (κ ≈ {cond:.3g}): about {math.log10(cond):.0f} digits of accuracy "
            "may be lost"
        )
    checks = [
        Check(
            method="residual",
            kind="numerical",
            outcome="passed" if rel <= 1e3 * eps else "failed",
            detail=f"relative residual ||Ax-b|| / (||A|| ||x|| + ||b||) = {rel:.3g}",
            residual=rel,
            tolerance=1e3 * eps,
        ),
        Check(
            method="independent_method",
            kind="numerical",
            outcome="passed" if agree else "inconclusive",
            detail="least-squares solution (SVD) agrees with the LU solution",
        ),
    ]
    return OpResult(
        output={
            "solution": [float(v) for v in x],
            "condition_number": cond,
            "residual_norm": residual,
        },
        method="LU decomposition with partial pivoting (numpy.linalg.solve)",
        checks=checks,
        warnings=warnings,
        precision=f"{FLOAT}; relative error up to about κ·ε = {cond * eps:.3g}",
        convergence="not_applicable",
    )


def array(spec: NumericalSpec, limits: ComputeLimits) -> OpResult:
    np = load("numpy")
    assert spec.data is not None and spec.array_op is not None
    if len(spec.data) > limits.max_array_items:
        raise ComputeError("limit_exceeded", f"arrays are limited to {limits.max_array_items}")
    a = np.array(spec.data, dtype=float)
    op = spec.array_op
    checks: list[Check] = []
    fs = math.fsum(spec.data)

    def inv(ok: bool, detail: str, kind_cov: str = "full") -> None:
        checks.append(
            Check(
                method="invariant",
                kind="numerical",
                outcome="passed" if ok else "failed",
                coverage="full" if kind_cov == "full" else "partial",
                detail=detail,
            )
        )

    result: Any
    if op == "sum":
        result = float(a.sum())
        inv(close(result, fs, 1e-12), f"compensated summation (math.fsum) gives {fs!r}")
    elif op == "cumsum":
        result = [float(v) for v in np.cumsum(a)]
        inv(close(result[-1], fs, 1e-12), "last cumulative sum equals the total")
    elif op == "diff":
        if len(a) < 2:
            raise ComputeError("invalid_request", "diff needs at least two values")
        d = np.diff(a)
        result = [float(v) for v in d]
        inv(
            bool(np.allclose(np.concatenate([[a[0]], a[0] + np.cumsum(d)]), a)),
            "cumulative sum of the differences restores the data",
        )
    elif op == "sort":
        s = np.sort(a)
        result = [float(v) for v in s]
        inv(
            bool(np.all(s[1:] >= s[:-1])) and sorted(spec.data) == result,
            "output is non-decreasing and a permutation of the input",
        )
    elif op == "normalize":
        norm = float(np.linalg.norm(a))
        if norm == 0:
            raise ComputeError("numerical_error", "cannot normalise a zero vector")
        r = a / norm
        result = [float(v) for v in r]
        inv(close(float(np.linalg.norm(r)), 1.0, 1e-12), "the result has unit Euclidean norm")
    elif op == "zscore":
        sd = float(a.std(ddof=1)) if len(a) > 1 else 0.0
        if sd == 0:
            raise ComputeError("numerical_error", "standard deviation is zero")
        r = (a - a.mean()) / sd
        result = [float(v) for v in r]
        inv(
            abs(float(r.mean())) <= 1e-12 and close(float(r.std(ddof=1)), 1.0, 1e-12),
            "the result has mean 0 and sample standard deviation 1",
        )
    elif op == "minmax":
        span = float(a.max() - a.min())
        if span == 0:
            raise ComputeError("numerical_error", "all values are equal")
        r = (a - a.min()) / span
        result = [float(v) for v in r]
        inv(float(r.min()) == 0.0 and close(float(r.max()), 1.0, 1e-12), "the result spans [0, 1]")
    elif op == "log":
        if bool(np.any(a <= 0)):
            raise ComputeError("numerical_error", "log needs positive values")
        r = np.log(a)
        result = [float(v) for v in r]
        inv(bool(np.allclose(np.exp(r), a, rtol=1e-12)), "exp(log(x)) restores the data")
    elif op == "scale":
        assert spec.factor is not None
        result = [float(v) for v in a * spec.factor]
        inv(
            close(math.fsum(result), fs * spec.factor, 1e-9),
            "scaled sum equals scaled total",
            "partial",
        )
    else:  # dot
        assert spec.other is not None
        if len(spec.other) != len(spec.data):
            raise ComputeError("invalid_request", "dot needs vectors of the same length")
        result = float(np.dot(a, np.array(spec.other, dtype=float)))
        ref = math.fsum(x * y for x, y in zip(spec.data, spec.other, strict=True))
        inv(close(result, ref, 1e-9), f"compensated sum of products gives {ref!r}")
    return OpResult(
        output={"operation": op, "result": result, "n": len(spec.data)},
        method=f"numpy {op}",
        checks=checks,
        precision=FLOAT,
        convergence="not_applicable",
    )


def run(spec: NumericalSpec, limits: ComputeLimits) -> OpResult:
    return {
        "evaluate": evaluate,
        "root": root,
        "integrate": integrate,
        "differentiate": differentiate,
        "minimize": minimize,
        "linear_system": linear_system,
        "array": array,
    }[spec.method](spec, limits)
