"""Day 14 hardening of the scientific engine. Offline.

* Worker governance: concurrency limit, queue limit and timeout, aggregate memory budget,
  process-wide cap, cancellation (event and task), timeouts, cleanup, repeated requests. These
  use a stand-in "python" that only sleeps, so they are deterministic and need no optional
  package.
* Direct, in-process unit tests of the operation implementations through
  ``worker.handle(..., arm_hook=False)`` so that coverage measures the operation logic (the
  real worker subprocess is not instrumented by coverage; ``test_scientific.py`` and
  ``test_simulation.py`` exercise it end to end).
"""

from __future__ import annotations

import asyncio
import os
import stat
import tempfile
from pathlib import Path
from typing import Any

import pytest

from vector.scientific import (
    LOW_MEMORY,
    STANDARD,
    ComputeEngine,
    ComputeError,
    WorkerExecutor,
    worker,
)
from vector.scientific import availability as avail
from vector.scientific import executor as executor_mod

HAS_SYMPY = avail.installed("sympy")
HAS_NUM = avail.installed("numpy") and avail.installed("scipy")
HAS_PINT = avail.installed("pint")

FAST = STANDARD.model_copy(update={"timeout_s": 1.0})
REQ = {"operation": "science.statistics", "params": {"analysis": "describe", "x": [1]}}


@pytest.fixture
def sleeper(tmp_path: Path) -> str:
    """A stand-in interpreter that ignores its arguments and sleeps (never answers)."""
    p = tmp_path / "sleepy-python"
    p.write_text("#!/bin/sh\nexec sleep 30\n")
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    return str(p)


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    status = Path(f"/proc/{pid}/status")
    return not (status.exists() and "State:\tZ" in status.read_text())


async def wait_active(ex: WorkerExecutor, n: int) -> None:
    for _ in range(200):
        if ex.stats()["active"] >= n and len(WorkerExecutor.live_workers()) >= n:
            return
        await asyncio.sleep(0.01)
    raise AssertionError("workers did not start")


# ---- governance ---------------------------------------------------------------------------


def test_capacity_exhausted_when_busy_and_no_queue(sleeper: str) -> None:
    ex = WorkerExecutor(sleeper, max_parallel=1, max_queue=0)

    async def scenario() -> tuple[str, str]:
        first = asyncio.create_task(ex.run(REQ, FAST))
        await wait_active(ex, 1)
        with pytest.raises(ComputeError) as busy:
            await ex.run(REQ, FAST)
        with pytest.raises(ComputeError) as slow:
            await first
        return busy.value.code, slow.value.code

    busy, slow = asyncio.run(scenario())
    assert busy == "capacity_exhausted" and slow == "timeout"
    assert ex.stats()["rejected"] == 1 and ex.stats()["active"] == 0
    assert WorkerExecutor.live_workers() == []


def test_queue_waits_then_runs_or_times_out(sleeper: str) -> None:
    ex = WorkerExecutor(sleeper, max_parallel=1, max_queue=1, queue_timeout_s=0.3)

    async def scenario() -> list[str]:
        first = asyncio.create_task(ex.run(REQ, FAST))
        await wait_active(ex, 1)
        codes = []
        try:
            await ex.run(REQ, FAST)  # waits 0.3 s in the queue, then gives up
        except ComputeError as exc:
            codes.append(exc.code)
        third = asyncio.create_task(ex.run(REQ, FAST))
        await asyncio.sleep(0.05)
        try:  # the queue (1) is taken by `third`: rejected at once
            await ex.run(REQ, FAST)
        except ComputeError as exc:
            codes.append(exc.code)
        for task in (first, third):
            try:
                await task
            except ComputeError as exc:
                codes.append(exc.code)
        return codes

    codes = asyncio.run(scenario())
    assert codes[0] == "capacity_exhausted" and codes[1] == "capacity_exhausted"
    assert codes[2] == "timeout"
    assert codes[3] in ("timeout", "capacity_exhausted")
    assert WorkerExecutor.live_workers() == []


def test_queued_request_runs_when_a_slot_frees(sleeper: str) -> None:
    ex = WorkerExecutor(sleeper, max_parallel=1, max_queue=1, queue_timeout_s=10)
    short = STANDARD.model_copy(update={"timeout_s": 0.3})

    async def scenario() -> list[str]:
        a = asyncio.create_task(ex.run(REQ, short))
        await wait_active(ex, 1)
        b = asyncio.create_task(ex.run(REQ, short))
        out = []
        for t in (a, b):
            try:
                await t
            except ComputeError as exc:
                out.append(exc.code)
        return out

    assert asyncio.run(scenario()) == ["timeout", "timeout"]  # b ran after a, never rejected
    assert ex.stats()["completed"] == 2 and ex.stats()["rejected"] == 0


def test_aggregate_memory_budget(sleeper: str) -> None:
    ex = WorkerExecutor(sleeper, max_parallel=4, max_queue=0, aggregate_memory_mb=1000)

    async def scenario() -> str:
        with pytest.raises(ComputeError) as too_big:
            await ex.run(REQ, STANDARD.model_copy(update={"memory_mb": 1200}))
        assert "aggregate budget" in too_big.value.message
        first = asyncio.create_task(ex.run(REQ, FAST))  # 768 MB reserved
        await wait_active(ex, 1)
        with pytest.raises(ComputeError) as second:  # 768 + 768 > 1000 though a slot is free
            await ex.run(REQ, FAST)
        with pytest.raises(ComputeError):
            await first
        return second.value.code

    assert asyncio.run(scenario()) == "capacity_exhausted"
    assert ex.stats()["memory_reserved_mb"] == 0


def test_process_wide_hard_cap(sleeper: str) -> None:
    executors = [WorkerExecutor(sleeper, max_parallel=1, max_queue=0) for _ in range(5)]
    cap = executor_mod.HARD_CAP

    async def scenario() -> str:
        tasks = [asyncio.create_task(e.run(REQ, FAST)) for e in executors[:cap]]
        for e in executors[:cap]:
            await wait_active(e, 1)
        assert len(WorkerExecutor.live_workers()) == cap
        with pytest.raises(ComputeError) as over:
            await executors[cap].run(REQ, FAST)
        for t in tasks:
            with pytest.raises(ComputeError):
                await t
        return over.value.code

    assert asyncio.run(scenario()) == "capacity_exhausted"
    assert WorkerExecutor.live_workers() == []


def test_cancel_event_and_task_cancellation_kill_the_worker(sleeper: str) -> None:
    ex = WorkerExecutor(sleeper, max_parallel=1, max_queue=1, queue_timeout_s=10)
    slow = STANDARD.model_copy(update={"timeout_s": 30.0})

    async def scenario() -> list[int]:
        ev = asyncio.Event()
        t = asyncio.create_task(ex.run(REQ, slow, ev))
        await wait_active(ex, 1)
        pids = WorkerExecutor.live_workers()
        ev.set()
        with pytest.raises(ComputeError) as c:
            await t
        assert c.value.code == "cancelled"
        # the awaiting task itself is cancelled (e.g. the tool service's timeout)
        t2 = asyncio.create_task(ex.run(REQ, slow))
        await wait_active(ex, 1)
        pids += WorkerExecutor.live_workers()
        t2.cancel()
        with pytest.raises(asyncio.CancelledError):
            await t2
        # cancellation while waiting in the queue
        t3 = asyncio.create_task(ex.run(REQ, slow))
        await wait_active(ex, 1)
        ev2 = asyncio.Event()
        queued = asyncio.create_task(ex.run(REQ, slow, ev2))
        await asyncio.sleep(0.05)
        ev2.set()
        with pytest.raises(ComputeError) as q:
            await queued
        assert q.value.code == "cancelled" and "waiting" in q.value.message
        t3.cancel()
        with pytest.raises(asyncio.CancelledError):
            await t3
        return pids

    pids = asyncio.run(scenario())
    assert len(pids) == 2 and not any(alive(p) for p in pids)
    assert WorkerExecutor.live_workers() == [] and ex.stats()["active"] == 0


def test_kill_all_stops_every_live_worker(sleeper: str) -> None:
    ex = WorkerExecutor(sleeper, max_parallel=2, max_queue=0)
    slow = STANDARD.model_copy(update={"timeout_s": 30.0})

    async def scenario() -> list[str]:
        tasks = [asyncio.create_task(ex.run(REQ, slow)) for _ in range(2)]
        await wait_active(ex, 2)
        assert WorkerExecutor.kill_all() == 2
        codes = []
        for t in tasks:
            with pytest.raises(ComputeError) as e:
                await t
            codes.append(e.value.code)
        return codes

    assert asyncio.run(scenario()) == ["worker_failed", "worker_failed"]
    assert WorkerExecutor.live_workers() == []


def test_repeated_requests_leave_no_process_or_directory() -> None:
    before = {p for p in os.listdir(tempfile.gettempdir()) if p.startswith("vector-compute-")}
    engine = ComputeEngine()

    async def scenario() -> list[str]:
        return [
            (
                await engine.compute(
                    "science.statistics", {"analysis": "describe", "x": [i, i + 1]}, origin={}
                )
            ).status
            for i in range(5)
        ]

    assert asyncio.run(scenario()) == ["completed"] * 5
    after = {p for p in os.listdir(tempfile.gettempdir()) if p.startswith("vector-compute-")}
    assert after <= before
    assert WorkerExecutor.live_workers() == []
    stats = engine.status()["workers"]
    assert stats["completed"] == 5 and stats["active"] == 0


def test_profiles_bound_concurrency_and_memory() -> None:
    assert LOW_MEMORY.max_workers == 1 and LOW_MEMORY.aggregate_memory_mb == 512
    assert LOW_MEMORY.max_workers * LOW_MEMORY.memory_mb <= LOW_MEMORY.aggregate_memory_mb
    assert STANDARD.max_workers * STANDARD.memory_mb <= STANDARD.aggregate_memory_mb
    low = ComputeEngine(LOW_MEMORY).status()["workers"]
    assert low["max_parallel"] == 1 and low["max_queue"] == 2
    assert low["process_hard_cap"] == executor_mod.HARD_CAP
    # governance settings do not change a computation's reproducibility digest
    from vector.scientific.engine import request_digest

    a = request_digest("x", {"a": 1}, STANDARD)
    assert a == request_digest("x", {"a": 1}, STANDARD.model_copy(update={"max_workers": 1}))


# ---- operation logic, in process (measured by coverage) -----------------------------------


def handle(op: str, params: dict[str, Any], limits: Any = STANDARD) -> dict[str, Any]:
    return worker.handle(
        {"operation": op, "params": params, "limits": limits.model_dump(mode="json")},
        {},
        arm_hook=False,
    )


def ok(op: str, params: dict[str, Any]) -> dict[str, Any]:
    r = handle(op, params)
    assert r["ok"], r.get("error")
    return r


def err(op: str, params: dict[str, Any], code: str) -> None:
    r = handle(op, params)
    assert not r["ok"] and r["error"]["code"] == code, r


def test_handle_rejects_unknown_operations_and_bad_params() -> None:
    assert handle("nope", {})["error"]["code"] == "unsupported_operation"
    assert handle("science.statistics", {"analysis": "describe"})["error"]["code"] == (
        "invalid_request"
    )


STATS = [
    ({"analysis": "describe", "x": [1, 2, 3, 4, None]}, "descriptive"),
    ({"analysis": "describe", "x": [2, 2, 3], "sample": False}, "descriptive"),
    ({"analysis": "percentiles", "x": [1, 2, 3, 4, 5], "percentiles": [10, 50, 90]}, None),
    ({"analysis": "correlation", "x": [1, 2, 3, 4, 5], "y": [2, 4, 5, 4, 5]}, "descriptive"),
    ({"analysis": "covariance", "x": [1, 2, 3], "y": [1, 2, 4]}, None),
    ({"analysis": "regression", "x": [1, 2, 3, 4], "y": [2, 4.1, 5.9, 8.2]}, "descriptive"),
    ({"analysis": "distribution", "x": [1, 2, 2, 3, 3, 3, 4, 4, 5, 9]}, None),
    ({"analysis": "outliers", "x": [1, 2, 2, 3, 3, 3, 4, 4, 5, 90]}, None),
]


@pytest.mark.parametrize(("params", "key"), STATS)
def test_statistics_operations_in_process(params: dict[str, Any], key: str | None) -> None:
    r = ok("science.statistics", params)
    assert r["verification"]["status"] in (
        "numerically_verified",
        "partially_verified",
        "computed",
    )
    if key:
        assert key in r["output"]


def test_statistics_errors_in_process() -> None:
    err(
        "science.statistics",
        {"analysis": "correlation", "x": [1, 2, 3], "y": [1, 2]},
        "invalid_request",
    )
    err("science.statistics", {"analysis": "describe", "x": [None, None]}, "invalid_request")


SYMBOLIC = [
    ("math.simplify", {"expression": "(x^2-1)/(x-1)"}),
    ("math.simplify", {"expression": "x^2 + 5x + 6", "mode": "factor"}),
    ("math.simplify", {"expression": "(x+1)^3", "mode": "expand"}),
    ("math.simplify", {"expression": "1/x + 1/(x+1)", "mode": "together"}),
    ("math.simplify", {"expression": "(x^2-1)/(x+1)", "mode": "cancel"}),
    ("math.simplify", {"expression": "sin(x)^2 + cos(x)^2", "mode": "trigsimp"}),
    ("math.simplify", {"expression": "sqrt(x^2)", "assume": "positive"}),
    ("math.substitute", {"expression": "x^2 + y", "values": {"x": "2", "y": "pi"}}),
    ("math.equivalent", {"left": "sin(x)^2 + cos(x)^2", "right": "1"}),
    ("math.equivalent", {"left": "(x+1)^2", "right": "x^2 + 1"}),
    ("math.solve", {"equations": ["x^2 - 5x + 6 = 0"]}),
    ("math.solve", {"equations": ["x^2 + 1 = 0"], "domain": "real"}),
    ("math.solve", {"equations": ["x + y = 3", "x - y = 1"]}),
    ("math.solve", {"equations": ["x^5 - x + 1 = 0"]}),
    ("math.solve", {"equations": ["sin(x) = 0"]}),
    ("math.solve", {"equations": ["exp(x) = 2"], "domain": "real"}),
    ("math.differentiate", {"expression": "sin(x)*x^2", "variable": "x"}),
    ("math.differentiate", {"expression": "x^3", "variable": "x", "order": 2, "at": "2"}),
    ("math.integrate", {"expression": "x^2", "variable": "x", "lower": "0", "upper": "1"}),
    ("math.integrate", {"expression": "cos(x)", "variable": "x"}),
    ("math.integrate", {"expression": "exp(-x^2)", "variable": "x", "lower": "0", "upper": "1"}),
    ("math.limit", {"expression": "sin(x)/x", "variable": "x", "point": "0"}),
    ("math.limit", {"expression": "1/x", "variable": "x", "point": "0", "direction": "+"}),
    ("math.series", {"expression": "exp(x)", "variable": "x", "order": 5}),
    ("math.matrix", {"operation": "determinant", "a": [["1", "2"], ["3", "4"]]}),
    ("math.matrix", {"operation": "inverse", "a": [["2", "0"], ["0", "4"]]}),
    ("math.matrix", {"operation": "eigen", "a": [["2", "0"], ["0", "3"]]}),
    ("math.matrix", {"operation": "rank", "a": [["1", "2"], ["2", "4"]]}),
    ("math.matrix", {"operation": "transpose", "a": [["1", "2"], ["3", "4"]]}),
    ("math.matrix", {"operation": "trace", "a": [["1", "2"], ["3", "4"]]}),
    ("math.matrix", {"operation": "rref", "a": [["1", "2"], ["3", "4"]]}),
    ("math.matrix", {"operation": "multiply", "a": [["1", "2"]], "b": [["3"], ["4"]]}),
    ("math.matrix", {"operation": "add", "a": [["1"]], "b": [["2"]]}),
    ("math.matrix", {"operation": "subtract", "a": [["1"]], "b": [["2"]]}),
    ("math.matrix", {"operation": "solve", "a": [["2", "1"], ["1", "3"]], "b": [["3"], ["5"]]}),
]


@pytest.mark.skipif(not HAS_SYMPY, reason="needs the symbolic extra")
@pytest.mark.parametrize(("op", "params"), SYMBOLIC)
def test_symbolic_operations_in_process(op: str, params: dict[str, Any]) -> None:
    r = handle(op, params)
    assert r["ok"], r
    assert r["verification"]["status"] != "symbolically_verified" or any(
        c["kind"] == "symbolic" and c["coverage"] == "full" for c in r["verification"]["checks"]
    )


@pytest.mark.skipif(not HAS_SYMPY, reason="needs the symbolic extra")
def test_symbolic_errors_in_process() -> None:
    err("math.matrix", {"operation": "inverse", "a": [["1", "2"], ["2", "4"]]}, "singular_matrix")
    err("math.simplify", {"expression": "foo(x)"}, "invalid_expression")


NUMERICAL = [
    {
        "method": "evaluate",
        "expression": "sin(x)+y",
        "variables": ["x", "y"],
        "values": {"x": 1, "y": 2},
    },
    # variables omitted: taken from values (a planner wrote "a * 7" with {"a": 3})
    {"method": "evaluate", "expression": "a * 7", "values": {"a": 3}},
    {"method": "root", "expression": "cos(x) - x", "bracket": [0, 1]},
    {"method": "root", "expression": "x^3 - 2", "x0": [1.0]},
    {"method": "integrate", "expression": "exp(-x^2)", "lower": 0, "upper": 1},
    {"method": "differentiate", "expression": "sin(x)", "point": 1.0},
    {"method": "minimize", "expression": "(x-2)^2 + 1", "lower": 0, "upper": 5},
    {
        "method": "minimize",
        "expression": "(x-1)^2 + (y+2)^2",
        "variables": ["x", "y"],
        "x0": [0, 0],
    },
    {"method": "linear_system", "matrix": [[2, 1], [1, 3]], "rhs": [3, 5]},
    {"method": "array", "data": [3, 1, 2], "array_op": "sort"},
    {"method": "array", "data": [1, 2, 3], "array_op": "sum"},
    {"method": "array", "data": [1, 2, 3], "array_op": "cumsum"},
    {"method": "array", "data": [1, 2, 3], "array_op": "scale", "factor": 2},
    {"method": "array", "data": [1, 2, 3], "array_op": "dot", "other": [1, 1, 1]},
    {"method": "array", "data": [1, 2, 3], "array_op": "zscore"},
]


@pytest.mark.skipif(not HAS_NUM, reason="needs the numerical extra")
@pytest.mark.parametrize("params", NUMERICAL)
def test_numerical_operations_in_process(params: dict[str, Any]) -> None:
    r = handle("science.numerical", params)
    assert r["ok"], r
    assert r["precision"]  # numerical results always state their precision


@pytest.mark.skipif(not HAS_NUM, reason="needs the numerical extra")
def test_numerical_errors_in_process() -> None:
    err(
        "science.numerical",
        {"method": "root", "expression": "x^2 + 1", "bracket": [0, 1]},
        "invalid_request",
    )
    err(
        "science.numerical",
        {"method": "linear_system", "matrix": [[1, 2], [2, 4]], "rhs": [1, 2]},
        "singular_matrix",
    )
    r = ok("science.numerical", {"method": "root", "expression": "x^2 + 1", "x0": [0.5]})
    assert r["convergence"] == "not_converged" and r["verification"]["status"] == "not_verified"


UNITS = [
    ("science.unit_convert", {"value": 1, "from_unit": "km", "to_unit": "m"}),
    ("science.unit_convert", {"value": 5, "from_unit": "كم", "to_unit": "متر"}),
    ("science.unit_convert", {"value": 100, "from_unit": "degC", "to_unit": "kelvin"}),
    (
        "science.quantity",
        {
            "expression": "d / t",
            "quantities": {"d": {"value": 100, "unit": "m"}, "t": {"value": 10, "unit": "s"}},
        },
    ),
    (
        "science.quantity",
        {
            "expression": "m * a",
            "quantities": {"m": {"value": 2, "unit": "kg"}, "a": {"value": 3, "unit": "m/s^2"}},
            "to_unit": "N",
        },
    ),
    (
        "science.dimensional_check",
        {
            "quantities": {
                "F": {"value": 1, "unit": "N"},
                "m": {"value": 1, "unit": "kg"},
                "a": {"value": 1, "unit": "m/s^2"},
            },
            "equation": "F = m*a",
        },
    ),
    (
        "science.dimensional_check",
        {
            "quantities": {"F": {"value": 1, "unit": "N"}, "m": {"value": 1, "unit": "kg"}},
            "equation": "F = m",
        },
    ),
    (
        "science.dimensional_check",
        {
            "quantities": {"v": {"value": 1, "unit": "m/s"}},
            "expression": "v",
            "expected_unit": "km/h",
        },
    ),
]


@pytest.mark.skipif(not HAS_PINT, reason="needs the units extra")
@pytest.mark.parametrize(("op", "params"), UNITS)
def test_unit_operations_in_process(op: str, params: dict[str, Any]) -> None:
    r = handle(op, params)
    assert r["ok"], r


@pytest.mark.skipif(not HAS_PINT, reason="needs the units extra")
def test_unit_errors_in_process() -> None:
    err(
        "science.unit_convert",
        {"value": 1, "from_unit": "kg", "to_unit": "m"},
        "dimension_mismatch",
    )
    err("science.unit_convert", {"value": 1, "from_unit": "foo", "to_unit": "m"}, "invalid_unit")
    err(
        "science.quantity",
        {
            "expression": "a + b",
            "quantities": {"a": {"value": 1, "unit": "m"}, "b": {"value": 1, "unit": "s"}},
        },
        "dimension_mismatch",
    )


def test_evaluate_takes_its_variables_from_values_unless_given() -> None:
    from vector.scientific.specs import NumericalSpec

    assert NumericalSpec(method="evaluate", expression="a*7", values={"a": 3}).variables == ["a"]
    given = NumericalSpec(method="evaluate", expression="x", values={"x": 1}, variables=["x", "y"])
    assert given.variables == ["x", "y"]
    assert NumericalSpec(method="root", expression="x-1", x0=[0.0]).variables == ["x"]


@pytest.mark.parametrize("text", ["-", "1", "dimensionless", "unitless"])
def test_a_plain_number_unit_is_read_as_dimensionless(text: str) -> None:
    """Live (D2 acceptance run 3): a planner wrote unit "-" for a plain number."""
    from vector.scientific.ops.units import normalise_unit

    assert normalise_unit(text)[0] == "dimensionless"
