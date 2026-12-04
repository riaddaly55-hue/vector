"""Scientific Computing Engine v0 (Day 13). Fully offline.

Tests that need an optional package (SymPy, NumPy/SciPy, Pint) skip when it is not installed;
the base-install CI job runs this file without them and exercises the parts that must work
without them (parser, statistics, dependency reporting, tool health, isolation).
"""

from __future__ import annotations

import ast
import asyncio
import json
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Any

import pytest

from tests.test_core import make_rig
from tests.test_research import QUESTION, make
from tests.test_tools import make_env
from vector.api.app import planning_tools
from vector.guardian import USER, Actor, ActorKind, Autonomy
from vector.persistence import Database
from vector.scientific import (
    LOW_MEMORY,
    OPERATIONS,
    STANDARD,
    ComputationRecord,
    ComputeEngine,
    ComputeError,
    interpret,
    profile,
)
from vector.scientific import availability as avail
from vector.scientific import expr as E
from vector.scientific.engine import request_digest
from vector.scientific.verify import Check, status_of
from vector.tools import ComputeService, ToolContext

HAS_SYMPY = avail.installed("sympy")
HAS_NUM = avail.installed("numpy") and avail.installed("scipy")
HAS_PINT = avail.installed("pint")
sympy_only = pytest.mark.skipif(not HAS_SYMPY, reason="optional extra 'symbolic' not installed")
numerical_only = pytest.mark.skipif(not HAS_NUM, reason="optional extra 'numerical' missing")
units_only = pytest.mark.skipif(not HAS_PINT, reason="optional extra 'units' not installed")
SRC = Path(__file__).resolve().parents[1] / "src" / "vector"


@pytest.fixture(scope="module")
def engine() -> ComputeEngine:
    return ComputeEngine()


def run(engine: ComputeEngine, op: str, params: dict[str, Any], **kw: Any) -> ComputationRecord:
    return asyncio.run(engine.compute(op, params, origin={"actor": "user:test"}, **kw))


def done(engine: ComputeEngine, op: str, params: dict[str, Any]) -> ComputationRecord:
    rec = run(engine, op, params)
    assert rec.status == "completed", rec.errors
    return rec


def failed(engine: ComputeEngine, op: str, params: dict[str, Any], code: str) -> None:
    rec = run(engine, op, params)
    assert rec.status in ("failed", "timed_out", "cancelled"), rec.output
    assert rec.errors and rec.errors[0]["code"] == code, rec.errors
    assert rec.verification.status == "not_verified"
    assert rec.output is None


# ---- the safe expression language ------------------------------------------------------


def test_parser_builds_a_validated_tree_and_normalises_input() -> None:
    p = E.parse("2x + ٣×y − sin(π)", STANDARD)
    assert p.canonical == "2 * x + 3 * y - sin(pi)"
    assert p.variables == ("x", "y")
    assert any("Arabic-Indic digits" in n for n in p.notes)
    assert any("implicit multiplication" in n for n in p.notes)
    sq = E.parse("x² + √4", STANDARD)
    assert sq.canonical == "x^2 + sqrt(4)"
    lhs, rhs = E.parse_equation("x^2 = 4", STANDARD)
    assert lhs.variables == ("x",) and rhs.canonical == "4"
    # "E" is a variable (energy), never Euler's number
    assert E.parse("E", STANDARD).variables == ("E",)
    assert E.parse("m*c^2*E", STANDARD).variables == ("E", "c", "m")


@pytest.mark.parametrize(
    "text",
    [
        "__import__('os')",
        '__import__("os").system("id")',
        "x.__class__",
        "open(1)",
        "eval(1)",
        "lambda: 1",
        "[x for x in y]",
        "x; y",
        "1 +",
        "((x)",
        "",
        "x @ y",
        "os.system",
        "exec(1)",
        "getattr(x, 1)",
    ],
)
def test_invalid_or_hostile_expressions_are_rejected(text: str) -> None:
    with pytest.raises(ComputeError) as exc:
        E.parse(text, STANDARD)
    assert exc.value.code in ("invalid_expression", "limit_exceeded")


def test_parser_size_limits_reject_large_input() -> None:
    with pytest.raises(ComputeError) as long:
        E.parse("x+" * 2000 + "x", STANDARD)
    assert long.value.code == "limit_exceeded"
    with pytest.raises(ComputeError) as digits:
        E.parse("1" * 60, STANDARD)
    assert digits.value.code == "limit_exceeded"
    with pytest.raises(ComputeError) as power:
        E.parse("x^100000", STANDARD)
    assert power.value.code == "limit_exceeded"
    with pytest.raises(ComputeError) as deep:
        E.parse("(" * 60 + "x" + ")" * 60, STANDARD)
    assert deep.value.code == "limit_exceeded"
    with pytest.raises(ComputeError) as nodes:
        E.parse("+".join(f"x{i}" for i in range(9)) + "+" + "+".join(["1"] * 300), STANDARD)
    assert nodes.value.code == "limit_exceeded"


def test_numeric_compilation_uses_math_closures_not_code() -> None:
    f = E.compile_numeric(E.parse("sin(x)^2 + cos(x)^2", STANDARD).tree, ("x",))
    assert abs(f([0.7]) - 1.0) < 1e-12


def test_no_eval_exec_sympify_or_lambdify_in_the_scientific_package() -> None:
    """Expressions are data: the package never turns text into code."""
    banned_calls = {"eval", "exec", "compile", "sympify", "parse_expr", "lambdify", "S"}
    for path in [*(SRC / "scientific").rglob("*.py"), *(SRC / "simulation").rglob("*.py")]:
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                fn = node.func
                if isinstance(fn, ast.Attribute) and fn.attr == "compile":
                    continue  # re.compile
                name = fn.id if isinstance(fn, ast.Name) else getattr(fn, "attr", "")
                assert name not in banned_calls, f"{path.name}:{node.lineno} calls {name}"


# ---- symbolic mathematics ---------------------------------------------------------------


@sympy_only
def test_simplification_is_symbolically_verified(engine: ComputeEngine) -> None:
    rec = done(engine, "math.simplify", {"expression": "(x^2-1)/(x-1)"})
    assert rec.output["result"]["exact"] == "x + 1"
    assert rec.verification.status == "symbolically_verified"
    assert rec.normalized["expression"] == "(x^2 - 1) / (x - 1)"
    factored = done(engine, "math.simplify", {"expression": "x^2 + 5x + 6", "mode": "factor"})
    assert factored.output["result"]["exact"] == "(x + 2)*(x + 3)"


@sympy_only
def test_solving_equations_and_systems(engine: ComputeEngine) -> None:
    rec = done(engine, "math.solve", {"equations": ["x^2 - 5x + 6 = 0"]})
    assert [s["x"]["exact"] for s in rec.output["solutions"]] == ["2", "3"]
    assert rec.output["complete"] is True
    assert rec.verification.status == "symbolically_verified"
    methods = {c["method"] for c in rec.verification.model_dump()["checks"]}
    assert any("residual" in m or "substitut" in m for m in methods), methods
    system = done(engine, "math.solve", {"equations": ["x + y = 3", "x - y = 1"]})
    assert system.output["solutions"] == [
        {
            "x": {"exact": "2", "numeric": system.output["solutions"][0]["x"]["numeric"]},
            "y": {"exact": "1", "numeric": system.output["solutions"][0]["y"]["numeric"]},
        }
    ]
    assert system.output["classification"] == "linear"


@sympy_only
def test_quintic_roots_are_reported_not_dropped(engine: ComputeEngine) -> None:
    rec = done(engine, "math.solve", {"equations": ["x^5 - x + 1 = 0"]})
    assert rec.output["count"] == 5
    # completeness is an invariant (partial coverage), so never "symbolically verified"
    assert rec.verification.status != "symbolically_verified"


@sympy_only
def test_differentiation_and_integration(engine: ComputeEngine) -> None:
    d = done(engine, "math.differentiate", {"expression": "sin(x)*x^2", "variable": "x"})
    assert d.output["derivative"]["exact"] == "x^2*cos(x) + 2*x*sin(x)"
    assert d.verification.status in ("numerically_verified", "symbolically_verified")
    i = done(
        engine,
        "math.integrate",
        {"expression": "x^2", "variable": "x", "lower": "0", "upper": "1"},
    )
    assert i.output["value"]["exact"] == "1/3"
    assert any(c.kind == "numerical" and c.outcome == "passed" for c in i.verification.checks)
    anti = done(engine, "math.integrate", {"expression": "cos(x)", "variable": "x"})
    assert "sin(x)" in json.dumps(anti.output)
    assert any("constant" in a.lower() for a in [*anti.assumptions, *anti.limitations])


@sympy_only
def test_matrices(engine: ComputeEngine) -> None:
    det = done(engine, "math.matrix", {"operation": "determinant", "a": [["1", "2"], ["3", "4"]]})
    assert det.output["determinant"]["exact"] == "-2"
    inv = done(engine, "math.matrix", {"operation": "inverse", "a": [["2", "0"], ["0", "4"]]})
    assert "1/4" in json.dumps(inv.output)
    failed(
        engine,
        "math.matrix",
        {"operation": "inverse", "a": [["1", "2"], ["2", "4"]]},
        "singular_matrix",
    )
    with pytest.raises(ComputeError) as ragged:
        run(engine, "math.matrix", {"operation": "determinant", "a": [["1", "2"], ["3"]]})
    assert ragged.value.code == "invalid_request"
    failed(engine, "math.matrix", {"operation": "rank", "a": [["1"] * 9] * 9}, "limit_exceeded")


@sympy_only
def test_equivalence_proof_and_counterexample(engine: ComputeEngine) -> None:
    yes = done(engine, "math.equivalent", {"left": "sin(x)^2 + cos(x)^2", "right": "1"})
    assert yes.output["equivalent"] is True
    no = done(engine, "math.equivalent", {"left": "(x+1)^2", "right": "x^2 + 1"})
    assert no.output["equivalent"] is False
    assert no.output.get("counterexample")


# ---- numerical methods -----------------------------------------------------------------


@numerical_only
def test_root_finding_and_numerical_integration(engine: ComputeEngine) -> None:
    root = done(
        engine,
        "science.numerical",
        {"method": "root", "expression": "cos(x) - x", "bracket": [0, 1]},
    )
    assert abs(root.output["root"] - 0.7390851332151607) < 1e-9
    assert root.convergence == "converged"
    assert root.verification.status == "numerically_verified"
    assert root.precision  # never presented as exact
    quad = done(
        engine,
        "science.numerical",
        {"method": "integrate", "expression": "exp(-x^2)", "lower": 0, "upper": 1},
    )
    assert abs(quad.output["value"] - 0.746824132812427) < 1e-12
    assert quad.output["error_estimate"] < 1e-10
    assert quad.verification.status == "numerically_verified"


@numerical_only
def test_convergence_failure_is_reported_not_hidden(engine: ComputeEngine) -> None:
    rec = done(
        engine, "science.numerical", {"method": "root", "expression": "x^2 + 1", "x0": [0.5]}
    )
    assert rec.convergence == "not_converged"
    assert rec.verification.status == "not_verified"
    assert any("did not converge" in w for w in rec.warnings)
    failed(
        engine,
        "science.numerical",
        {"method": "root", "expression": "x^2 + 1", "bracket": [0, 1]},
        "invalid_request",
    )


@numerical_only
def test_numerical_instability_is_flagged(engine: ComputeEngine) -> None:
    # a divergent integral: the two methods disagree, the warning is preserved
    rec = done(
        engine,
        "science.numerical",
        {"method": "integrate", "expression": "1/x", "lower": 0, "upper": 1},
    )
    assert rec.verification.status == "not_verified"
    assert rec.convergence == "not_converged"
    assert any("QUADPACK" in w for w in rec.warnings)
    # an ill-conditioned system is refused, not solved
    failed(
        engine,
        "science.numerical",
        {"method": "linear_system", "matrix": [[1, 2], [2, 4]], "rhs": [1, 2]},
        "singular_matrix",
    )


@numerical_only
def test_numerical_linear_system_and_array(engine: ComputeEngine) -> None:
    rec = done(
        engine,
        "science.numerical",
        {"method": "linear_system", "matrix": [[2, 1], [1, 3]], "rhs": [3, 5]},
    )
    assert [round(v, 12) for v in rec.output["solution"]] == [0.8, 1.4]
    arr = done(
        engine, "science.numerical", {"method": "array", "data": [1, 2, 3], "array_op": "sum"}
    )
    assert arr.output["result"] == 6


# ---- statistics (no optional package needed for the descriptive part) -----------------


def test_descriptive_statistics_with_missing_data(engine: ComputeEngine) -> None:
    rec = done(engine, "science.statistics", {"analysis": "describe", "x": [1, 2, 3, 4, None]})
    d = rec.output["descriptive"]
    assert d["n"] == 4 and d["missing"] == 1 and d["mean"] == 2.5
    assert abs(d["variance"] - 5 / 3) < 1e-12 and d["variance_kind"] == "sample (n-1)"
    assert any("missing" in w and "not imputed" in w for w in rec.warnings)
    assert rec.verification.status in ("numerically_verified", "partially_verified")
    assert "inference" in rec.output  # kept apart from the description, even when absent


def test_regression_keeps_inference_apart_and_makes_no_causal_claim(engine: ComputeEngine) -> None:
    rec = done(
        engine,
        "science.statistics",
        {"analysis": "regression", "x": [1, 2, 3, 4], "y": [2, 4.1, 5.9, 8.2]},
    )
    assert abs(rec.output["descriptive"]["slope"] - 2.04) < 1e-12
    text = " ".join(rec.limitations).lower()
    assert "caus" in text
    assert rec.assumptions  # model assumptions are stated
    if not HAS_NUM:
        assert "requires SciPy" in str(rec.output["inference"])


@numerical_only
def test_correlation_inference_is_labelled(engine: ComputeEngine) -> None:
    rec = done(
        engine,
        "science.statistics",
        {"analysis": "correlation", "x": [1, 2, 3, 4, 5], "y": [2, 4, 5, 4, 5]},
    )
    assert abs(rec.output["descriptive"]["pearson_r"] - 0.7745966692414834) < 1e-12
    assert "null_hypothesis" in rec.output["inference"]


# ---- units -------------------------------------------------------------------------------


@units_only
def test_unit_conversion_and_dimensional_errors(engine: ComputeEngine) -> None:
    rec = done(engine, "science.unit_convert", {"value": 1, "from_unit": "km", "to_unit": "m"})
    assert rec.output["value"] == 1000.0 and rec.output_units == "m"
    assert {c.method for c in rec.verification.checks} >= {"round_trip"}
    failed(
        engine,
        "science.unit_convert",
        {"value": 1, "from_unit": "kg", "to_unit": "m"},
        "dimension_mismatch",
    )
    failed(
        engine,
        "science.unit_convert",
        {"value": 1, "from_unit": "foo", "to_unit": "m"},
        "invalid_unit",
    )
    failed(
        engine,
        "science.quantity",
        {
            "expression": "a + b",
            "quantities": {"a": {"value": 1, "unit": "m"}, "b": {"value": 1, "unit": "s"}},
        },
        "dimension_mismatch",
    )


@units_only
def test_quantity_arithmetic_keeps_units_and_dimensional_check(engine: ComputeEngine) -> None:
    rec = done(
        engine,
        "science.quantity",
        {
            "expression": "d / t",
            "quantities": {"d": {"value": 100, "unit": "m"}, "t": {"value": 10, "unit": "s"}},
        },
    )
    assert rec.output_units and "meter" in rec.output_units and "second" in rec.output_units
    check = done(
        engine,
        "science.dimensional_check",
        {
            "quantities": {
                "F": {"value": 1, "unit": "N"},
                "m": {"value": 1, "unit": "kg"},
                "a": {"value": 1, "unit": "m/s^2"},
            },
            "equation": "F = m*a",
        },
    )
    assert check.output["consistent"] is True and check.output["problems"] == []


@units_only
def test_arabic_units(engine: ComputeEngine) -> None:
    rec = done(engine, "science.unit_convert", {"value": 5, "from_unit": "كم", "to_unit": "متر"})
    assert rec.output["value"] == 5000.0
    # "م" is ambiguous (metre or minute): refused, never guessed
    failed(
        engine,
        "science.unit_convert",
        {"value": 1, "from_unit": "كم", "to_unit": "م"},
        "invalid_unit",
    )


# ---- verification status semantics --------------------------------------------------------


def test_verification_status_rules() -> None:
    def ck(kind: str, outcome: str, coverage: str = "full") -> Check:
        return Check(method="residual", kind=kind, outcome=outcome, coverage=coverage, detail="")  # type: ignore[arg-type]

    assert status_of([]) == "computed"
    assert status_of([ck("symbolic", "passed")]) == "symbolically_verified"
    assert status_of([ck("numerical", "passed")]) == "numerically_verified"
    assert status_of([ck("symbolic", "passed", "partial")]) == "partially_verified"
    assert (
        status_of([ck("numerical", "passed"), ck("numerical", "inconclusive")])
        == "partially_verified"
    )
    assert status_of([ck("symbolic", "passed"), ck("numerical", "failed")]) == "not_verified"
    assert status_of([ck("numerical", "inconclusive")]) == "not_verified"


def test_reproducibility_digest_is_stable(engine: ComputeEngine) -> None:
    a = request_digest("science.statistics", {"analysis": "describe", "x": [1, 2]}, STANDARD)
    b = request_digest("science.statistics", {"x": [1, 2], "analysis": "describe"}, STANDARD)
    c = request_digest("science.statistics", {"analysis": "describe", "x": [1, 3]}, STANDARD)
    assert a == b != c
    r1 = done(engine, "science.statistics", {"analysis": "describe", "x": [3, 1, 2]})
    r2 = done(engine, "science.statistics", {"analysis": "describe", "x": [3, 1, 2]})
    assert r1.output == r2.output
    assert r1.reproducibility.request_digest == r2.reproducibility.request_digest
    assert r1.reproducibility.deterministic and r1.reproducibility.environment
    for field in ("libraries", "limits", "isolation", "method", "precision", "convergence"):
        assert getattr(r1, field) not in (None, "", {}), field


# ---- worker isolation and resource limits ------------------------------------------------


def test_isolation_probe_reports_what_was_actually_enforced(engine: ComputeEngine) -> None:
    out = asyncio.run(engine.probe())
    assert out["ok"] is True
    tests = out["tests"]
    assert tests["file_write"].startswith("refused")
    assert tests["process"].startswith("refused")
    assert tests["socket_after_hook"].startswith("refused")
    if out["isolation"]["network"].startswith("enforced"):
        assert tests["network_connect"].startswith("refused")
    else:  # honest report: no namespace here, the audit hook is the only barrier
        assert "not enforced" in out["isolation"]["network"]
    assert out["isolation"]["arbitrary_code"].startswith("disabled")
    status = engine.status()
    assert status["arbitrary_code_execution"] == "disabled"
    assert set(status["operations"]) == set(OPERATIONS)


def test_timeout_cpu_limit_and_cancellation_stop_the_worker() -> None:
    slow = {"expression": "factorial(100000000)"}
    if not HAS_SYMPY:
        pytest.skip("needs a long-running symbolic computation")
    t = run(ComputeEngine(STANDARD.model_copy(update={"timeout_s": 1.0})), "math.simplify", slow)
    assert t.status == "timed_out" and t.errors[0]["code"] == "timeout"
    c = run(
        ComputeEngine(STANDARD.model_copy(update={"cpu_s": 1, "timeout_s": 20})),
        "math.simplify",
        slow,
    )
    assert c.status == "failed" and c.errors[0]["code"] == "cpu_limit"

    async def cancelled() -> ComputationRecord:
        ev = asyncio.Event()
        asyncio.get_running_loop().call_later(0.5, ev.set)
        return await ComputeEngine().compute("math.simplify", slow, origin={}, cancel=ev)

    k = asyncio.run(cancelled())
    assert k.status == "cancelled" and k.errors[0]["code"] == "cancelled"
    assert k.verification.status == "not_verified"


@sympy_only
def test_output_size_limit(engine: ComputeEngine) -> None:
    small = ComputeEngine(STANDARD.model_copy(update={"max_output_bytes": 1000}))
    failed(
        small,
        "math.series",
        {"expression": "exp(x)", "variable": "x", "order": 12},
        "output_too_large",
    )


@sympy_only
def test_memory_limit_is_enforced() -> None:
    tight = ComputeEngine(
        STANDARD.model_copy(update={"memory_mb": 256, "cpu_s": 60, "timeout_s": 60})
    )
    rec = run(tight, "math.simplify", {"expression": "(a+b+c+d+e+f)^60", "mode": "expand"})
    assert rec.status == "failed" and rec.errors[0]["code"] == "memory_limit"
    assert rec.verification.status == "not_verified" and rec.output is None


def test_low_memory_profile_is_stricter() -> None:
    assert profile("low_memory") is LOW_MEMORY
    for field in ("max_nodes", "max_matrix_dim", "max_array_items", "memory_mb"):
        assert getattr(LOW_MEMORY, field) < getattr(STANDARD, field), field
    failed(
        ComputeEngine(LOW_MEMORY),
        "science.statistics",
        {"analysis": "describe", "x": [1.0] * 20_001},
        "limit_exceeded",
    )


# ---- optional packages -----------------------------------------------------------------------


def test_missing_optional_package_gives_a_structured_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real = avail.installed
    monkeypatch.setattr(avail, "installed", lambda name: False if name == "sympy" else real(name))
    eng = ComputeEngine()
    assert eng.missing_packages("math.solve") == ["sympy"]
    rec = run(eng, "math.solve", {"equations": ["x = 1"]})
    assert rec.status == "failed" and rec.errors[0]["code"] == "dependency_unavailable"
    assert "symbolic" in json.dumps(rec.errors[0]) or "sympy" in json.dumps(rec.errors[0])
    assert eng.missing_packages("science.statistics") == []


def test_base_install_imports_nothing_optional(tmp_path: Path) -> None:
    """The application, the tools and the statistics operation work with the scientific
    packages made unimportable (as in a base install)."""
    script = textwrap.dedent(
        """
        import importlib.abc, sys
        class Block(importlib.abc.MetaPathFinder):
            def find_spec(self, name, path=None, target=None):
                if name.split(".")[0] in {"sympy", "mpmath", "numpy", "scipy", "pint"}:
                    raise ImportError("blocked: " + name)
        sys.meta_path.insert(0, Block())
        import vector.api.app, vector.scientific, vector.tools
        from vector.scientific.limits import STANDARD
        from vector.scientific.ops import statistics
        from vector.scientific.specs import StatisticsSpec
        r = statistics.run(StatisticsSpec(analysis="describe", x=[1.0, 2.0, 3.0]), STANDARD)
        assert r.output["descriptive"]["mean"] == 2.0, r.output
        bad = [m for m in sys.modules if m.split(".")[0] in {"sympy", "numpy", "scipy", "pint"}]
        assert not bad, bad
        print("ok")
        """
    )
    out = subprocess.run(  # noqa: S603
        [sys.executable, "-c", script], capture_output=True, text=True, timeout=120, cwd=tmp_path
    )
    assert out.returncode == 0, out.stderr[-2000:]
    assert out.stdout.strip().endswith("ok")


# ---- understanding requests (English and Arabic) -----------------------------------------------


@pytest.mark.parametrize(
    ("text", "tool", "lang"),
    [
        ("solve x^2 - 4 = 0", "math.solve", "en"),
        ("حل x² − ٤ = 0", "math.solve", "ar"),
        ("differentiate sin(x)*x", "math.differentiate", "en"),
        ("اشتق sin(x)", "math.differentiate", "ar"),
        ("integrate x^2 from 0 to 1", "math.integrate", "en"),
        ("convert 5 km to m", "science.unit_convert", "en"),
        ("حول 5 كم إلى متر", "science.unit_convert", "ar"),
        ("mean of 1, 2, 3, 4", "science.statistics", "en"),
    ],
)
def test_interpret_english_and_arabic(text: str, tool: str, lang: str) -> None:
    i = interpret(text)
    assert i is not None and i.tool_id == tool and i.language == lang
    OPERATIONS[tool].spec.model_validate(i.arguments)  # always a valid structured request


@pytest.mark.parametrize("text", ['solve __import__("os")', "hello", "integrate open(1)"])
def test_interpret_refuses_what_it_cannot_validate(text: str) -> None:
    assert interpret(text) is None


# ---- tools, Guardian and persistence ----------------------------------------------------------


def compute_env(tmp: Path, **kw: Any) -> Any:
    e = make_env(tmp, **kw)
    e.svc.base = ToolContext(
        workspace=e.svc.base.workspace,
        web=e.svc.base.web,
        compute=ComputeService(e.db, ComputeEngine()),
    )
    return e


def test_tools_are_registered_with_schemas_limits_and_no_other_capability(tmp_path: Path) -> None:
    e = compute_env(tmp_path)
    defs = {
        d.id: d
        for d in (t.definition for t in e.registry.list())
        if d.id.startswith(("math.", "science."))
    }
    assert set(defs) == set(OPERATIONS)
    for d in defs.values():
        assert d.required_capabilities == ("compute.structured",)
        assert d.risk == 0 and d.side_effect == "compute"
        assert d.input_schema["additionalProperties"] is False
        assert d.timeout_s > STANDARD.timeout_s and d.limits.max_input_bytes
    health = {h["tool_id"]: h for h in e.svc.health()}
    assert health["science.statistics"]["state"] == "available"
    if not HAS_SYMPY:
        assert health["math.solve"]["state"] == "unavailable"
        assert "uv sync --extra symbolic" in " ".join(health["math.solve"]["reasons"])
    e.db.close()


def test_tool_call_goes_through_guardian_and_is_persisted(tmp_path: Path) -> None:
    e = compute_env(tmp_path)
    rec = e.run("science.statistics", {"analysis": "describe", "x": [1, 2, 3]})
    assert rec.status == "completed", rec.error
    out = rec.result["output"]
    assert out["verification"]["status"] in ("numerically_verified", "partially_verified")
    assert "does not establish the truth of its input assumptions" in out["text"]
    assert rec.provenance["ref"] == f"computation:{out['computation_id']}"
    assert any(r.action == "execute:science.statistics" for r in e.guardian.audit.recent(50))
    row = e.svc.base.compute.get(out["computation_id"])
    assert row is not None and row.execution_id == rec.id and row.actor == "agent:research"
    assert row.record["original_input"]["x"] == [1, 2, 3]
    deliver = e.svc.deliverable(rec.id)
    assert (
        deliver["trust"] == "untrusted"
        and deliver["verification_status"] == out["verification"]["status"]
    )
    # a failing computation fails the tool call and still leaves a record
    bad = e.run("science.statistics", {"analysis": "describe", "x": []})
    assert bad.status == "refused" and bad.error["code"] == "invalid_arguments"
    e.db.close()
    # persistence survives a restart
    db = Database.open(tmp_path / "tools.db")
    again = ComputeService(db).get(out["computation_id"])
    assert again is not None and again.record == row.record
    db.close()


def test_guardian_refusals_apply_to_computation_tools(tmp_path: Path) -> None:
    e = compute_env(tmp_path)
    # the user can switch a computation tool off; Guardian-facing pipeline refuses it
    e.registry.set_enabled("science.statistics", False, actor="user:owner")
    off = e.run("science.statistics", {"analysis": "describe", "x": [1, 2]})
    assert off.status == "refused" and off.error["code"] == "tool_disabled"
    e.registry.set_enabled("science.statistics", True, actor="user:owner")
    # compute.structured is R0: Guardian allows it even at autonomy L0, and audits it
    e.guardian.set_autonomy(Actor(ActorKind.AGENT, "research"), Autonomy.L0, by=USER)
    held = e.run("science.statistics", {"analysis": "describe", "x": [1, 2]})
    assert held.status == "completed"
    # the evolution engine is contained to R0/R1, so it can compute but nothing more
    evo = e.run("science.statistics", {"analysis": "describe", "x": [1, 2]}, actor="evolution:e")
    assert evo.status == "completed"
    # arbitrary code (compute.sandbox, R3) is never autonomous: Guardian holds it for the
    # user, and the evolution engine is refused outright
    from vector.guardian.models import ActionRequest, CapabilityRequest, Risk, Verdict

    sandbox = ActionRequest(
        tool="python.exec", capabilities=(CapabilityRequest(name="compute.sandbox"),), risk=Risk.R3
    )
    agent = e.guardian.authorize(Actor(ActorKind.AGENT, "mathematics"), sandbox)
    assert not agent.allowed and agent.verdict is not Verdict.ALLOW
    evolution = e.guardian.authorize(Actor(ActorKind.EVOLUTION, "e"), sandbox)
    assert evolution.verdict is Verdict.DENY
    # arbitrary-code capability is never granted to a computation tool
    from vector.guardian.models import CAPABILITIES

    assert "compute.sandbox" in CAPABILITIES
    assert all(
        "compute.sandbox" not in t.definition.required_capabilities for t in e.registry.list()
    )
    # a computation tool cannot be asked for anything outside its schema
    extra = e.run("science.statistics", {"analysis": "describe", "x": [1], "path": "/etc/passwd"})
    assert extra.status == "refused" and extra.error["code"] == "invalid_arguments"
    assert e.guardian.audit.verify().ok
    e.db.close()


# ---- agents --------------------------------------------------------------------------------------


@sympy_only
def test_agent_workflow_computes_through_guardian(tmp_path: Path) -> None:
    rig = make_rig(tmp_path / "core.db", tools=planning_tools())
    e = make_env(tmp_path, db=rig.db)
    e.svc.base = ToolContext(
        workspace=e.svc.base.workspace, compute=ComputeService(rig.db, ComputeEngine())
    )
    co = rig.core.coordinator
    co.tools = e.svc
    run_ = asyncio.run(co.run("Solve the equation x^2 - 5*x + 6 = 0 for x"))
    view = co.get(run_.id)
    assert "mathematics" in {a["agent_id"] for a in view["assignments"]}
    proposed = [ev for ev in view["events"] if ev["kind"] == "tool_proposed"]
    assert proposed and proposed[0]["detail"]["tool_id"] == "math.solve"
    assert proposed[0]["detail"]["status"] == "completed"
    findings = [
        f for r in view["results"] for f in r["body"]["findings"] if f["epistemic"] == "computed"
    ]
    assert findings and "verification: symbolically_verified" in findings[0]["statement"]
    rows = ComputeService(rig.db).list(execution_id=proposed[0]["detail"]["execution_id"])
    assert len(rows) == 1 and rows[0].operation == "math.solve"
    rig.db.close()


def test_agents_cannot_import_the_worker() -> None:
    for path in (SRC / "agents").rglob("*.py"):
        text = path.read_text()
        for forbidden in (
            "scientific.executor",
            "scientific.worker",
            "scientific.engine",
            "subprocess",
        ):
            assert forbidden not in text, (path.name, forbidden)


def test_verification_agent_flags_unverified_computations() -> None:
    from vector.agents.verification import _COMPUTED

    m = _COMPUTED.search(
        "Computed with math.solve (computation abc; verification: not_verified): x"
    )
    assert m and m.group(1) == "not_verified"


# ---- research integration ---------------------------------------------------------------------


def test_research_calculation_is_linked_and_kept_apart(tmp_path: Path) -> None:
    r = make(tmp_path, None)
    r.tools.base = ToolContext(
        workspace=r.tools.base.workspace, compute=ComputeService(r.db, ComputeEngine())
    )
    out = r.create(QUESTION)
    rid = out["run"]["research_id"]
    calc = asyncio.run(
        r.engine.compute(
            rid,
            "science.statistics",
            {"analysis": "describe", "x": [10, 12, 15]},
            actor="user:owner",
            purpose="mean capacity gain of the user's own measurements",
        )
    )
    assert calc["execution"]["status"] == "completed"
    c = calc["calculation"]
    assert c["inputs"] == "user_provided" and c["purpose"].startswith("mean capacity")
    assert c["verification_status"] in ("numerically_verified", "partially_verified")
    view = r.engine.get(rid)
    assert [x["computation_id"] for x in view["calculations"]] == [calc["computation_id"]]
    # unknown evidence ids, other tools and agents are refused
    from vector.research import ResearchError

    with pytest.raises(ResearchError):
        asyncio.run(
            r.engine.compute(
                rid,
                "science.statistics",
                {"analysis": "describe", "x": [1]},
                actor="user:owner",
                purpose="p",
                inputs_from=["nope"],
            )
        )
    with pytest.raises(ResearchError):
        asyncio.run(
            r.engine.compute(rid, "file.read", {"path": "a"}, actor="user:owner", purpose="p")
        )
    with pytest.raises(ResearchError):
        asyncio.run(
            r.engine.compute(
                rid,
                "science.statistics",
                {"analysis": "describe", "x": [1]},
                actor="agent:research",
                purpose="p",
            )
        )
    # the next report shows the calculation in its own section, never as evidence or finding
    rep = r.cont(rid)["report"]
    body = rep["body"]
    assert len(body["calculations"]) == 1
    assert all(f.get("claim_id") for f in body["findings"])
    assert any("do not establish that those inputs are true" in x for x in body["limitations"])
    md = rep["markdown"]
    assert "## Calculations" in md
    assert "A computation cannot independently establish the truth of its input assumptions" in md
    assert md.index("## Calculations") < md.index("## Hypotheses")
    assert "user-provided inputs" in md
    r.db.close()


def test_research_compute_api_route(client: Any, auth: dict[str, str], ctx: Any) -> None:
    created = client.post("/api/v1/research", json={"question": QUESTION}, headers=auth)
    if created.status_code == 403:
        pytest.skip("research disabled in this profile")
    rid = created.json()["run"]["research_id"]
    r = client.post(
        f"/api/v1/research/{rid}/computations",
        json={
            "tool_id": "science.statistics",
            "arguments": {"analysis": "describe", "x": [1, 2, 3]},
            "purpose": "check",
        },
        headers=auth,
    )
    assert r.status_code == 200, r.text
    assert r.json()["execution"]["status"] == "completed"
    bad = client.post(
        f"/api/v1/research/{rid}/computations",
        json={"tool_id": "file.read", "arguments": {}, "purpose": "x"},
        headers=auth,
    )
    assert bad.status_code == 422
    status = client.get("/api/v1/science/status", headers=auth).json()
    assert status["arbitrary_code_execution"] == "disabled"
    listed = client.get("/api/v1/science/computations", headers=auth).json()["items"]
    assert listed and listed[0]["research_id"] == rid
    assert client.get("/api/v1/science/status").status_code == 401


def test_migration_round_trip(tmp_path: Path) -> None:
    db = Database.open(tmp_path / "m.db")
    with db.read() as uow:
        assert list(uow.scientific.computations()) == []
    db.close()
