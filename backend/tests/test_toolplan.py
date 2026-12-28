"""Model-planned engine missions (offline): plan schema and registry validation, references,
checks, the planner's repair rounds and fallback reporting, and the Core path end to end with
a scripted model and the real scientific tools.

The model is scripted here (no network). These tests are evidence of the validation and
execution machinery, not of any model's planning quality; that is measured live and recorded
in docs/verification/core-model-planning.md.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
from dataclasses import dataclass, field
from typing import Any

import pytest

from vector.api.app import AppContext
from vector.core import toolplan as TP
from vector.core.engines import EngineResult
from vector.core.lifecycle import TaskState
from vector.core.orchestrator import ChatCommand, multi_step, toolplan_text, wants_tools
from vector.core.toolplanner import ToolPlanner
from vector.guardian.models import USER
from vector.memory.models import MemoryQuery

# ---- helpers ------------------------------------------------------------------------------


def step(
    sid: str, tool: str, args: dict[str, Any], deps: list[str] | None = None, **kw: Any
) -> dict[str, Any]:
    return {
        "id": sid,
        "tool_id": tool,
        "purpose": "p",
        "arguments": args,
        "depends_on": deps or [],
        **kw,
    }


def plan(
    steps: list[dict[str, Any]], checks: list[dict[str, Any]] | None = None, **kw: Any
) -> dict[str, Any]:
    return {
        "schema_id": TP.SCHEMA_ID,
        "needs_tools": True,
        "language": "en",
        "steps": steps,
        "checks": checks if checks is not None else [],
        **kw,
    }


SOLVE = step("s1", "math.solve", {"equations": ["x**2 - 4 = 0"], "variables": ["x"]})
GOOD = plan(
    [
        SOLVE,
        step(
            "s2",
            "math.substitute",
            {"expression": "x**2 - 4", "values": {"x": {"$ref": "s1.result.solutions[0].x"}}},
            ["s1"],
            role="verify",
        ),
    ],
    [{"step": "s2", "path": "result.value", "op": "approx", "value": 0, "tolerance": 1e-9}],
    answer_template="x = {s1.result.solutions[0].x}",
)


@dataclass
class Port:
    """A fake tool port: a few tools, argument checks, scripted outputs."""

    enabled: set[str] = field(default_factory=lambda: {"math.solve", "math.substitute"})
    outputs: dict[str, list[EngineResult]] = field(default_factory=dict)
    calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)

    def available(self, tool_id: str) -> bool:
        return tool_id in self.enabled

    def specs(self, tool_ids: Any) -> list[TP.ToolSpec]:
        schema = {"type": "object", "properties": {"x": {"type": "string"}}, "required": ["x"]}
        return [TP.ToolSpec(t, f"{t} tool", schema, {"type": "object"}) for t in tool_ids]

    def check_arguments(self, tool_id: str, arguments: dict[str, Any]) -> list[str]:
        if tool_id == "math.solve" and "equations" not in arguments:
            return ["equations: Field required"]
        return []

    async def run(self, tool_id: str, arguments: dict[str, Any], **_: Any) -> EngineResult:
        self.calls.append((tool_id, arguments))
        queue = self.outputs.get(tool_id) or [EngineResult("completed", output={})]
        return queue.pop(0) if len(queue) > 1 else queue[0]


@dataclass
class Routed:
    text: str
    provider: str = "gemini"
    model: str = "gemini-3.5-flash-lite"
    decision_id: str = "d1"
    attempts: list[dict[str, Any]] = field(
        default_factory=lambda: [{"cost_status": "owner_free_tier"}]
    )

    @property
    def result(self) -> Any:
        return type("R", (), {"text": self.text})()


class Router:
    def __init__(self, replies: list[Any]) -> None:
        self.replies = replies
        self.requests: list[Any] = []

    async def generate(self, route: Any, messages: Any, **kw: Any) -> Routed:
        self.requests.append((route, messages, kw))
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r if isinstance(r, Routed) else Routed(r if isinstance(r, str) else json.dumps(r))


SOLVED = EngineResult(
    "completed",
    output={
        "result": {"solutions": [{"x": "-2"}, {"x": "2"}]},
        "verification": {"status": "symbolically_verified"},
    },
    execution_id="e1",
)
ZERO = EngineResult(
    "completed",
    output={"result": {"value": 0}, "verification": {"status": "numerically_verified"}},
    execution_id="e2",
)


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def validate(p: dict[str, Any], port: Port | None = None) -> TP.Validation:
    parsed, errors = TP.parse(json.dumps(p))
    assert parsed is not None, errors
    port = port or Port()
    return TP.validate(parsed, port.available, port.check_arguments)


# ---- library ------------------------------------------------------------------------------


def test_parse_accepts_fenced_json_and_reports_schema_errors() -> None:
    parsed, errors = TP.parse("```json\n" + json.dumps(GOOD) + "\n```")
    assert parsed is not None and not errors and parsed.steps[1].role == "verify"
    parsed, errors = TP.parse('{"needs_tools": true, "steps": [{"id": "s1", "tool": "x"}]}')
    assert parsed is None and any("tool_id" in e for e in errors)
    assert TP.parse("no json here") == (None, ["the reply is not a JSON object"])


def test_valid_plan_passes() -> None:
    v = validate(GOOD)
    assert v.ok and v.order == ["s1", "s2"]


@pytest.mark.parametrize(
    ("mutate", "needle"),
    [
        (lambda p: p["steps"][0].update(tool_id="math.telepathy"), "not one of the listed"),
        (lambda p: p["steps"][0].update(tool_id="science.statistics"), "not registered"),
        (lambda p: p["steps"][0].update(arguments={}), "equations: Field required"),
        (lambda p: p["steps"][1].update(depends_on=[]), "not in depends_on"),
        (lambda p: p["steps"][1].update(depends_on=["s3"]), "earlier step"),
        (lambda p: p.update(checks=[]), "no checks"),
        (
            lambda p: p.update(checks=[{"step": "s2", "path": "result", "op": "exists"}]),
            "only test presence",
        ),
        (
            lambda p: p.update(checks=[{"step": "s2", "path": "r", "op": "approx"}]),
            "needs a numeric value",
        ),
        (lambda p: p.update(checks=[{"step": "s9", "path": "r", "op": "exists"}]), "unknown step"),
    ],
)
def test_invalid_plans_are_rejected_with_reasons(mutate: Any, needle: str) -> None:
    p = json.loads(json.dumps(GOOD))
    mutate(p)
    v = validate(p)
    assert not v.ok and any(needle in e for e in v.errors), v.errors


def test_no_tools_plan_is_valid_only_without_steps() -> None:
    assert validate({"schema_id": TP.SCHEMA_ID, "needs_tools": False, "steps": []}).ok
    bad = {"schema_id": TP.SCHEMA_ID, "needs_tools": False, "steps": [SOLVE]}
    assert not validate(bad).ok


def test_references_resolve_or_explain() -> None:
    outs = {"s1": {"result": {"solutions": [{"x": "-2"}, {"x": "2"}], "n": 2}}}
    assert TP.resolve({"v": {"$ref": "s1.result.solutions[1].x"}}, outs) == {"v": "2"}
    assert TP.resolve("{{s1.result.n}}", outs) == 2
    assert TP.resolve("n={{s1.result.n}} roots", outs) == "n=2 roots"
    with pytest.raises(TP.RefError, match=r"no key 'roots'.*has \['solutions', 'n'\]"):
        TP.lookup(outs, "s1.result.roots")
    with pytest.raises(TP.RefError, match="out of range"):
        TP.lookup(outs, "s1.result.solutions[5]")
    # an index into a dict keyed by name names the keys (observed live: displacements[1])
    nodes = {"s1": {"result": {"displacements": {"n1": {"uy": 0}, "n2": {"uy": -0.0167}}}}}
    with pytest.raises(TP.RefError, match=r"keyed by name.*\['n1', 'n2'\]"):
        TP.lookup(nodes, "s1.result.displacements[1].uy")


def test_checks_compare_values_steps_and_magnitudes() -> None:
    outs = {
        "s1": {"result": {"displacement": -0.0166667, "obj": {"exact": "0", "numeric": "0"}}},
        "s2": {"result": {"value": 0.0166667}},
    }

    def chk(**kw: Any) -> TP.CheckResult:
        return TP.run_check(TP.PlanCheck(step="s1", **kw), outs)

    assert not chk(path="result.displacement", op="approx", value={"$ref": "s2.result.value"},
                   tolerance=1e-6).passed  # fmt: skip
    assert chk(path="result.displacement", op="approx", value={"$ref": "s2.result.value"},
               tolerance=1e-6, absolute=True).passed  # fmt: skip
    assert chk(path="result.obj", op="equals", value=0).passed
    assert chk(path="result.displacement", op="between", value=-1, upper=0).passed
    loose = chk(path="result.displacement", op="approx", value=-0.02, tolerance=1.0)
    assert not loose.passed and "capped at 5%" in loose.detail
    assert not chk(path="result.missing", op="exists").passed


def test_catalogue_signature_is_compact_and_follows_refs() -> None:
    schema = {
        "type": "object",
        "properties": {
            "a": {"type": "number"},
            "b": {"anyOf": [{"$ref": "#/$defs/B"}, {"type": "null"}]},
            "mode": {"enum": ["x", "y"]},
        },
        "required": ["a"],
        "$defs": {
            "B": {
                "type": "object",
                "properties": {"c": {"type": "array", "items": {"type": "string"}}},
            }
        },
    }
    assert TP.signature(schema) == '{a: number, b?: {c?: [string]}, mode?: "x"|"y"}'
    assert "s1.result.n = 2" in "\n".join(TP.skeleton({"result": {"n": 2}}, "s1"))


def test_gate_and_reply_text() -> None:
    assert wants_tools("Simulate a cantilever beam with a 10 kN tip load")
    assert wants_tools("احسب تكامل sin(x) من 0 إلى pi")
    assert not wants_tools("hello there, how are you?")
    assert not wants_tools("tell me a joke")
    assert multi_step("Make a 100x100x5 mm plate with 4 holes, then compute its mass")
    assert multi_step("صمّم صفيحة ثم احسب كتلتها")
    assert not multi_step("solve x^2 - 4 = 0")


def test_a_step_path_written_as_text_in_a_check_is_rejected() -> None:
    # observed live (local 4B model): "value": "s1.result.value" compared literally
    p = json.loads(json.dumps(GOOD))
    p["checks"][0] = {"step": "s2", "path": "result.value", "op": "equals", "value": "s1.x"}
    v = validate(p)
    assert not v.ok and any('{"$ref": "s1.x"}' in e for e in v.errors)


# ---- planner ------------------------------------------------------------------------------


def test_plans_executes_and_verifies() -> None:
    port = Port(outputs={"math.solve": [SOLVED], "math.substitute": [ZERO]})
    router = Router([GOOD])
    tp = ToolPlanner(router, port, preferred_providers=("gemini",))
    report = run(tp.plan("solve x^2-4=0 and check", actor="user:owner"))
    assert report.status == "planned" and report.valid
    route = router.requests[0][0]
    assert route.preferred_providers == ("gemini",) and route.allow_cross_provider_fallback
    assert router.requests[0][2]["response_schema"] == {"type": "object"}  # JSON mode only
    run(tp.execute(report, actor="user:owner", conversation_id="c", task_id="t"))
    assert report.status == "completed" and report.verified
    # the reference was resolved before the call: the tool got the real value
    assert port.calls[1][1]["values"] == {"x": "-2"}
    assert report.answer == "x = -2"
    d = report.to_dict()
    assert d["planned_by"] == {"provider": "gemini", "model": "gemini-3.5-flash-lite"}
    assert d["model_calls"][0]["cost_status"] == "owner_free_tier"
    text = toolplan_text(report, "en")
    assert "Planned by gemini/gemini-3.5-flash-lite" in text and "verified" in text


def test_invalid_draft_gets_repair_rounds_with_the_validator_messages() -> None:
    bad = json.loads(json.dumps(GOOD))
    bad["steps"][0]["arguments"] = {}
    router = Router([bad, bad, GOOD])
    report = run(ToolPlanner(router, Port()).plan("m", actor="user:owner"))
    assert report.status == "planned" and len(report.rounds) == 3
    repair_msg = router.requests[1][1][-1].content
    assert "equations: Field required" in repair_msg


def test_still_invalid_after_repairs_is_reported_not_executed() -> None:
    bad = json.loads(json.dumps(GOOD))
    bad["steps"][0]["tool_id"] = "math.telepathy"
    port = Port()
    tp = ToolPlanner(Router([bad, bad, bad]), port)
    report = run(tp.plan("m", actor="user:owner"))
    assert report.status == "invalid_plan" and not report.valid
    run(tp.execute(report, actor="user:owner", conversation_id="c", task_id="t"))
    assert port.calls == []


def test_unavailable_model_and_no_tools() -> None:
    from vector.router import RoutingError

    report = run(
        ToolPlanner(Router([RoutingError("no_model", "none", "d0")]), Port()).plan(
            "m", actor="user:owner"
        )
    )
    assert report.status == "planner_unavailable" and report.model_calls[0].error
    chat = {"schema_id": TP.SCHEMA_ID, "needs_tools": False, "steps": []}
    report = run(ToolPlanner(Router([chat]), Port()).plan("hi", actor="user:owner"))
    assert report.status == "no_tools"


def test_fallback_model_is_reported() -> None:
    routed = Routed(
        json.dumps(GOOD),
        provider="openai_compat",
        model="qwen3-4b",
        attempts=[{"status": "rate_limited"}, {"cost_status": "free_local"}],
    )
    report = run(ToolPlanner(Router([routed]), Port()).plan("m", actor="user:owner"))
    call = report.model_calls[0]
    assert call.fallback and call.model == "qwen3-4b" and call.cost_status == "free_local"


def test_awaiting_approval_stops_the_plan() -> None:
    port = Port(outputs={"math.solve": [EngineResult("awaiting_approval", execution_id="e9")]})
    tp = ToolPlanner(Router([GOOD]), port)
    report = run(tp.plan("m", actor="user:owner"))
    run(tp.execute(report, actor="user:owner", conversation_id="c", task_id="t"))
    assert report.status == "awaiting_approval" and len(port.calls) == 1 and not report.verified


def test_runtime_reference_repair_keeps_completed_steps() -> None:
    wrong = json.loads(json.dumps(GOOD))
    wrong["steps"][1]["arguments"]["values"]["x"] = {"$ref": "s1.result.roots[0]"}
    port = Port(outputs={"math.solve": [SOLVED], "math.substitute": [ZERO]})
    tp = ToolPlanner(Router([wrong, GOOD]), port)
    report = run(tp.plan("m", actor="user:owner"))
    run(tp.execute(report, actor="user:owner", conversation_id="c", task_id="t"))
    assert report.status == "completed"
    assert [c.purpose for c in report.model_calls] == ["draft", "runtime_repair"]
    assert [c[0] for c in port.calls] == ["math.solve", "math.substitute"]  # s1 not re-run


def test_failed_check_fails_the_mission() -> None:
    wrong = json.loads(json.dumps(GOOD))
    wrong["checks"][0]["value"] = 5
    port = Port(outputs={"math.solve": [SOLVED], "math.substitute": [ZERO]})
    tp = ToolPlanner(Router([wrong]), port)
    report = run(tp.plan("m", actor="user:owner"))
    run(tp.execute(report, actor="user:owner", conversation_id="c", task_id="t"))
    assert report.status == "failed" and not report.verified


def test_an_answer_with_an_unresolved_value_is_not_verified() -> None:
    # observed live (try-it mode): the plan skipped the mass step, so the answer read
    # "its mass is [n/a] kg" while every planned check passed and the footer said "verified"
    gap = json.loads(json.dumps(GOOD))
    gap["answer_template"] = "x = {s1.result.solutions[0].x}, mass {s3.result.value} kg"
    port = Port(outputs={"math.solve": [SOLVED], "math.substitute": [ZERO]})
    tp = ToolPlanner(Router([gap]), port)
    report = run(tp.plan("m", actor="user:owner"))
    run(tp.execute(report, actor="user:owner", conversation_id="c", task_id="t"))
    assert report.status == "failed" and not report.verified
    assert "[n/a]" in report.answer
    miss = [c for c in report.checks if c["op"] == "answer"]
    assert len(miss) == 1 and not miss[0]["passed"] and "has no output" in miss[0]["detail"]
    assert (miss[0]["step"], miss[0]["path"]) == ("s3", "result.value")
    assert "NOT verified" in toolplan_text(report, "en")


def test_an_answer_path_miss_gets_the_check_repair_round() -> None:
    wrong = json.loads(json.dumps(GOOD))
    wrong["answer_template"] = "x = {s1.result.roots[0]}"  # not in the real output
    port = Port(outputs={"math.solve": [SOLVED], "math.substitute": [ZERO]})
    tp = ToolPlanner(Router([wrong, GOOD]), port)
    report = run(tp.plan("m", actor="user:owner"))
    run(tp.execute(report, actor="user:owner", conversation_id="c", task_id="t"))
    assert [c.purpose for c in report.model_calls] == ["draft", "check_repair"]
    assert report.status == "completed" and report.verified and report.answer == "x = -2"
    assert len(port.calls) == 2  # nothing re-run


def test_check_repair_takes_only_checks_even_if_the_reply_rewrites_steps() -> None:
    wrong = json.loads(json.dumps(GOOD))
    wrong["checks"][0]["path"] = "result.residual"  # not in the real output
    fixed = json.loads(json.dumps(GOOD))
    fixed["steps"][1]["purpose"] = "reworded by the model"  # ignored: steps already ran
    port = Port(outputs={"math.solve": [SOLVED], "math.substitute": [ZERO]})
    tp = ToolPlanner(Router([wrong, fixed]), port)
    report = run(tp.plan("m", actor="user:owner"))
    run(tp.execute(report, actor="user:owner", conversation_id="c", task_id="t"))
    assert [c.purpose for c in report.model_calls] == ["draft", "check_repair"]
    assert report.status == "completed" and report.verified
    assert len(port.calls) == 2  # nothing re-run


def test_check_repair_rejects_checks_on_unknown_steps() -> None:
    wrong = json.loads(json.dumps(GOOD))
    wrong["checks"][0]["path"] = "result.residual"
    bogus = json.loads(json.dumps(GOOD))
    bogus["checks"][0]["step"] = "s7"
    port = Port(outputs={"math.solve": [SOLVED], "math.substitute": [ZERO]})
    tp = ToolPlanner(Router([wrong, bogus]), port)
    report = run(tp.plan("m", actor="user:owner"))
    run(tp.execute(report, actor="user:owner", conversation_id="c", task_id="t"))
    assert report.status == "failed" and not report.verified


def test_a_check_on_a_whole_object_gets_a_path_repair() -> None:
    # observed live: "result equals 10" where the number sat at result.determinant.exact
    shallow = json.loads(json.dumps(GOOD))
    shallow["checks"][0] = {"step": "s1", "path": "result", "op": "equals", "value": "-2"}
    deep = json.loads(json.dumps(shallow))
    deep["checks"][0]["path"] = "result.solutions[0].x"
    port = Port(outputs={"math.solve": [SOLVED], "math.substitute": [ZERO]})
    tp = ToolPlanner(Router([shallow, deep]), port)
    report = run(tp.plan("m", actor="user:owner"))
    run(tp.execute(report, actor="user:owner", conversation_id="c", task_id="t"))
    assert [c.purpose for c in report.model_calls] == ["draft", "check_repair"]
    assert report.status == "completed" and report.verified


def test_check_repair_cannot_change_what_a_check_expects() -> None:
    # observed live with a 4B model: after seeing a failed verify output, the repair rewrote
    # the check to expect that failure; only paths may change once outputs have been seen
    wrong = json.loads(json.dumps(GOOD))
    wrong["checks"][0]["path"] = "result.residual"
    fitted = json.loads(json.dumps(GOOD))
    fitted["checks"][0] = {"step": "s2", "path": "result.value", "op": "equals", "value": 0}
    port = Port(outputs={"math.solve": [SOLVED], "math.substitute": [ZERO]})
    tp = ToolPlanner(Router([wrong, fitted]), port)
    report = run(tp.plan("m", actor="user:owner"))
    run(tp.execute(report, actor="user:owner", conversation_id="c", task_id="t"))
    assert [c.purpose for c in report.model_calls] == ["draft", "check_repair"]
    assert report.status == "failed" and not report.verified
    assert report.validation_errors == ["check repair changed what a check expects"]


def test_runtime_repair_cannot_rewrite_checks_on_completed_steps() -> None:
    wrong = json.loads(json.dumps(GOOD))
    wrong["steps"][1]["arguments"]["values"]["x"] = {"$ref": "s1.result.roots[0]"}
    wrong["checks"].append({"step": "s1", "path": "result.count", "op": "equals", "value": 2})
    fitted = json.loads(json.dumps(GOOD))  # drops the s1 check after seeing s1's output
    port = Port(outputs={"math.solve": [SOLVED], "math.substitute": [ZERO]})
    tp = ToolPlanner(Router([wrong, fitted]), port)
    report = run(tp.plan("m", actor="user:owner"))
    run(tp.execute(report, actor="user:owner", conversation_id="c", task_id="t"))
    assert report.status == "failed" and not report.verified
    assert report.validation_errors == ["runtime repair changed checks on completed steps"]


# ---- Core path with the real tool service ---------------------------------------------------


class Sink:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    async def __call__(self, event: dict[str, Any]) -> None:
        self.events.append(event)

    def of(self, kind: str) -> list[dict[str, Any]]:
        return [e for e in self.events if e["type"] == kind]


def test_core_runs_a_model_plan_through_guardian(ctx: AppContext) -> None:
    pytest.importorskip("sympy")
    p = plan(
        [
            step("s1", "math.solve", {"equations": ["x**2 - 9 = 0"], "variables": ["x"]}),
            step(
                "s2",
                "math.substitute",
                {
                    "expression": "x**2 - 9",
                    "values": {"x": {"$ref": "s1.result.solutions[1].x.exact"}},
                },
                ["s1"],
                role="verify",
            ),
        ],
        [
            {"step": "s1", "path": "result.count", "op": "equals", "value": 2},
            {"step": "s2", "path": "result.result", "op": "equals", "value": 0},
        ],
        answer_template="Roots: {s1.result.solutions[0].x.exact} and {s1.result.solutions[1].x.exact}.",
    )
    ctx.core.toolplanner = ToolPlanner(Router([p]), ctx.core.engines)
    sink = Sink()
    text = "Please find both roots of x squared minus nine equals zero and verify them"
    out = asyncio.run(ctx.core.handle(ChatCommand(request_id="toolplan-1", content=text), sink))
    assert out.state is TaskState.COMPLETED, sink.events[-3:]
    assert sink.of("plan.proposed")[0]["planned_by"]["provider"] == "gemini"
    assert [e["state"] for e in sink.of("plan.step")] == ["run", "completed", "run", "completed"]
    assert "Roots: -3 and 3." in out.text and "Planned by gemini/" in out.text
    # the HUD's plan card: each finished step reports its execution, timing and verification,
    # and the checks arrive once with the verdict
    done = [e for e in sink.of("plan.step") if e["state"] == "completed"]
    assert all(e["execution_id"] and e["latency_s"] >= 0 for e in done)
    (checked,) = sink.of("plan.checked")
    assert checked["verified"] is True and len(checked["checks"]) == 2
    msgs = ctx.core.conversations.list_messages(out.conversation_id)
    meta = next(m for m in msgs if m.id == out.result_message_id).metadata
    assert meta["verified"] is True and meta["planned_by"]["provider"] == "gemini"
    # every step went through the tool service and Guardian's audit
    actions = [r.action for r in ctx.guardian.audit.recent(50)]
    assert actions.count("core.engine.request") == 2


def test_core_falls_through_to_chat_when_the_planner_finds_no_tools(ctx: AppContext) -> None:
    chat = {"schema_id": TP.SCHEMA_ID, "needs_tools": False, "steps": []}
    ctx.core.toolplanner = ToolPlanner(Router([chat]), ctx.core.engines)
    sink = Sink()
    asyncio.run(
        ctx.core.handle(
            ChatCommand(
                request_id="toolplan-2", content="what research do you find most exciting?"
            ),
            sink,
        )
    )
    skipped = sink.of("plan.skipped")
    assert skipped and skipped[0]["status"] == "no_tools"
    assert not sink.of("plan.proposed")


def test_core_asks_the_planner_once_when_it_is_unavailable(ctx: AppContext) -> None:
    from vector.router import RoutingError

    router = Router([RoutingError("no_model", "none", "d0"), RoutingError("no_model", "x", "d1")])
    ctx.core.toolplanner = ToolPlanner(router, ctx.core.engines)
    text = "Simulate a cantilever beam with a 10 kN tip load, then verify the deflection"
    asyncio.run(ctx.core.handle(ChatCommand(request_id="toolplan-3", content=text), Sink()))
    assert len(router.requests) == 1  # not asked again after the rules found nothing


@pytest.mark.parametrize(
    "error",
    [
        "provider gemini: overloaded (503)",
        # after a 429 the Router cools the provider down and reports it as unavailable
        "no eligible model for planning (needs planning >= 2); 6 rejected: not_configured (4), "
        "provider_unavailable (2)",
    ],
)
def test_a_busy_planning_model_is_reported_not_hidden(ctx: AppContext, error: str) -> None:
    # observed live (try-it mode): Gemini "overloaded" twice, and a 429 cool-down; the request
    # fell through to chat routing, which told the owner to configure a provider
    router = Router([RuntimeError(error)])
    ctx.core.toolplanner = ToolPlanner(router, ctx.core.engines)
    text = "Simulate a cantilever beam with a 10 kN tip load, then verify the deflection"
    sink = Sink()
    asyncio.run(ctx.core.handle(ChatCommand(request_id="toolplan-busy", content=text), sink))
    errors = [e for e in sink.events if (e.get("error") or {}).get("code") == "planner_busy"]
    assert errors, [e["type"] for e in sink.events]
    assert "busy right now" in errors[-1]["error"]["message"]
    assert "configure" not in errors[-1]["error"]["message"]


def test_used_up_daily_quotas_are_reported_with_the_reset_time(ctx: AppContext) -> None:
    # every planning model refused for its daily quota: one call (no busy retries) and a reply
    # that says when the quota comes back instead of "try again in a minute"
    error = (
        "RoutingError: no eligible model for planning (needs planning >= 2); 3 rejected: "
        "daily_quota_used (2), failed_this_request (2), not_configured (1)"
    )
    router = Router([RuntimeError(error), RuntimeError(error), RuntimeError(error)])
    ctx.core.toolplanner = ToolPlanner(router, ctx.core.engines)
    text = "Simulate a cantilever beam with a 10 kN tip load, then verify the deflection"
    sink = Sink()
    asyncio.run(ctx.core.handle(ChatCommand(request_id="toolplan-quota", content=text), sink))
    assert len(router.requests) == 1
    errors = [e for e in sink.events if (e.get("error") or {}).get("code") == "planner_quota_daily"]
    assert errors, [e["type"] for e in sink.events]
    assert "08:00 UTC" in errors[-1]["error"]["message"]


def test_resolved_arguments_are_validated_and_repaired() -> None:
    p = json.loads(json.dumps(GOOD))
    p["steps"].append(
        step("s3", "math.solve", {"equations": {"$ref": "s1.result.solutions"}}, ["s1"])
    )
    fixed = json.loads(json.dumps(GOOD))

    class Strict(Port):
        def check_arguments(self, tool_id: str, arguments: dict[str, Any]) -> list[str]:
            eq = arguments.get("equations")
            if tool_id == "math.solve" and not (
                isinstance(eq, list) and all(isinstance(x, str) for x in eq)
            ):
                return ["equations: Input should be a list of strings"]
            return []

    port = Strict(outputs={"math.solve": [SOLVED], "math.substitute": [ZERO]})
    tp = ToolPlanner(Router([p, fixed]), port)
    report = run(tp.plan("m", actor="user:owner"))
    run(tp.execute(report, actor="user:owner", conversation_id="c", task_id="t"))
    assert report.status == "completed"
    assert report.retried and "list of strings" in (report.retried[0].error or "")
    assert [c[0] for c in port.calls] == ["math.solve", "math.substitute"]  # never sent


def test_a_key_one_level_off_is_relocated_only_when_unique() -> None:
    """Observed live (ar-math, twice): ``s1.result.numeric`` for math.integrate's
    ``s1.result.value.numeric``. Re-pointed only to the same key name, only when unique."""
    out = {
        "s1": {"result": {"definite": True, "value": {"exact": "1", "numeric": 1.0}}},
        "s2": {"result": {"a": {"x": 1}, "b": {"x": 2}}},
    }
    assert TP.relocate(out, "s1.result.numeric") == "s1.result.value.numeric"
    assert TP.relocate(out, "s1.result.value.numeric") is None  # already resolves
    assert TP.relocate(out, "s2.result.x") is None  # two candidates: not guessed
    assert TP.relocate(out, "s1.result.missing") is None
    assert TP.relocate(out, "s1.result[0]") is None  # indices are never relocated
    plan = TP.ToolPlan.model_validate(
        {
            "needs_tools": True,
            "steps": [
                {"id": "s1", "tool_id": "math.integrate", "purpose": "p", "arguments": {}},
                {"id": "s2", "tool_id": "science.numerical", "purpose": "p", "arguments": {}},
            ],
            "checks": [
                {"step": "s1", "path": "result.numeric", "op": "approx", "value": 1.0},
                {
                    "step": "s1",
                    "path": "result.value.numeric",
                    "op": "approx",
                    "value": {"$ref": "s1.result.numeric"},
                },
            ],
            "answer_template": "The integral is {s1.result.numeric}.",
        }
    )
    fixed, notes = TP.relocate_plan(plan, out)
    assert [c.path for c in fixed.checks] == ["result.value.numeric", "result.value.numeric"]
    assert fixed.checks[1].value == {"$ref": "s1.result.value.numeric"}
    assert TP.fill(fixed.answer_template, out) == "The integral is 1."
    assert len(notes) == 3 and all("→ s1.result.value.numeric" in n for n in notes)
    assert all(TP.run_check(c, out).passed for c in fixed.checks)


def _counting(port: Any) -> list[str]:
    calls: list[str] = []
    real = port.run

    async def run(tool_id: str, arguments: dict[str, Any], **kw: Any) -> EngineResult:
        calls.append(tool_id)
        return await real(tool_id, arguments, **kw)

    port.run = run
    return calls


THERMO = "sim.living_room.thermostat"
PAUSING = plan(
    [
        # a read that needs no optional extras (the base CI job has no SymPy)
        step("s1", "home.list", {}),
        step("s2", "home.command", {"device_id": THERMO, "action": "set_setpoint", "value": 21}),
        step("s3", "home.status", {"device_ids": [THERMO]}, ["s2"], role="verify"),
    ],
    [
        {"step": "s1", "path": "devices", "op": "nonempty"},
        {"step": "s2", "path": "verification", "op": "equals", "value": "verified"},
        {"step": "s3", "path": "devices", "op": "nonempty"},
    ],
    answer_template="Setpoint 21: {s2.verification}.",
)


def test_a_plan_pauses_for_approval_and_resumes_from_that_step(ctx: AppContext) -> None:
    """D2.2: the plan pauses at the step Guardian holds; resuming before the owner decides
    changes nothing; after Approve it continues from that step and never re-runs s1."""
    ctx.core.toolplanner = ToolPlanner(Router([PAUSING]), ctx.core.engines)
    calls = _counting(ctx.core.engines)
    sink = Sink()
    text = "Simplify 20 + 1, then set the living room thermostat to 21 and check its status"
    out = asyncio.run(ctx.core.handle(ChatCommand(request_id="tp-pause", content=text), sink))
    assert out.state is TaskState.BLOCKED
    assert calls == ["home.list", "home.command"]
    paused = [e for e in sink.of("plan.step") if e["state"] == "awaiting_approval"]
    assert paused and paused[0]["step"] == "s2"
    run_id = sink.of("plan.proposed")[0]["run_id"]
    run = ctx.core.planruns.get(run_id)
    assert run is not None and run.status == "awaiting_approval"
    assert run.paused_execution_id == paused[0]["execution_id"]
    # the stored notice carries the card with the run id (the HUD's Approve & continue)
    notice = [m for m in ctx.core.conversations.list_messages(out.conversation_id)][-1]
    assert notice.metadata["toolplan"]["run_id"] == run_id

    # resuming before the owner decides: still paused, nothing ran
    r = asyncio.run(ctx.core.resume_plan(run_id))
    assert r == {**r, "resumed": False, "reason": "approval_pending"}
    assert calls == ["home.list", "home.command"]

    ex = ctx.tools.get_record(run.paused_execution_id)
    ctx.guardian.resolve(ex.approval_id, True, by=USER)
    r = asyncio.run(ctx.core.resume_plan(run_id))
    assert r["resumed"] is True and r["run"]["status"] == "completed", r["run"]["report"]
    assert calls == ["home.list", "home.command", "home.status"]  # s1 not re-run
    rep = r["run"]["report"]
    assert rep["verified"] is True and [s["status"] for s in rep["steps"]] == ["completed"] * 3
    last = ctx.core.conversations.list_messages(out.conversation_id)[-1]
    assert last.role == "assistant" and last.metadata["kind"] == "toolplan.result"
    assert "Setpoint 21: verified." in last.content
    # a second resume is a no-op
    assert asyncio.run(ctx.core.resume_plan(run_id))["resumed"] is False


def test_a_denied_step_ends_the_plan_as_refused(ctx: AppContext) -> None:
    ctx.core.toolplanner = ToolPlanner(Router([PAUSING]), ctx.core.engines)
    sink = Sink()
    text = "Simplify 20 + 1, then set the living room thermostat to 21 and check its status"
    asyncio.run(ctx.core.handle(ChatCommand(request_id="toolplan-deny", content=text), sink))
    run_id = sink.of("plan.proposed")[0]["run_id"]
    run = ctx.core.planruns.get(run_id)
    assert run is not None and run.paused_execution_id
    ctx.guardian.resolve(ctx.tools.get_record(run.paused_execution_id).approval_id, False, by=USER)
    r = asyncio.run(ctx.core.resume_plan(run_id))
    assert r["run"]["status"] == "refused"
    assert [s["status"] for s in r["run"]["report"]["steps"]] == ["completed", "refused"]


def test_an_interrupted_run_resumes_without_rerunning_completed_steps(ctx: AppContext) -> None:
    pytest.importorskip("sympy")
    real = plan(
        [
            SOLVE,
            step(
                "s2",
                "math.substitute",
                {
                    "expression": "x**2 - 4",
                    "values": {"x": {"$ref": "s1.result.solutions[0].x.exact"}},
                },
                ["s1"],
                role="verify",
            ),
        ],
        [{"step": "s2", "path": "result.result.exact", "op": "equals", "value": "0"}],
        answer_template="x = {s1.result.solutions[0].x.exact}",
    )
    ctx.core.toolplanner = ToolPlanner(Router([real]), ctx.core.engines)
    sink = Sink()
    text = "Solve x squared minus four equals zero, then verify the root"
    out = asyncio.run(
        ctx.core.handle(ChatCommand(request_id="toolplan-interrupt", content=text), sink)
    )
    assert out.state is TaskState.COMPLETED
    run = ctx.core.planruns.get(sink.of("plan.proposed")[0]["run_id"])
    assert run is not None and run.status == "completed"
    # simulate a stop after s1: drop s2's run and output, mark the row running, restart
    run.data["steps"] = run.data["steps"][:1]
    run.data["outputs"] = {"s1": run.data["outputs"]["s1"]}
    run.status = "running"
    ctx.core.planruns.save(run)
    assert ctx.core.planruns.interrupt_running() == 1
    calls = _counting(ctx.core.engines)
    r = asyncio.run(ctx.core.resume_plan(run.id))
    assert r["run"]["status"] == "completed" and calls == ["math.substitute"]


def test_plan_run_routes_list_resume_and_audit(
    ctx: AppContext, client: Any, auth: dict[str, str]
) -> None:
    ctx.core.toolplanner = ToolPlanner(Router([PAUSING]), ctx.core.engines)
    sink = Sink()
    text = "Simplify 20 + 1, then set the living room thermostat to 21 and check its status"
    asyncio.run(ctx.core.handle(ChatCommand(request_id="toolplan-api01", content=text), sink))
    run_id = sink.of("plan.proposed")[0]["run_id"]
    assert client.get("/api/v1/core/plans").status_code == 401  # token required
    items = client.get("/api/v1/core/plans", headers=auth).json()["items"]
    assert items[0]["id"] == run_id and items[0]["status"] == "awaiting_approval"
    assert items[0]["progress"] == {"done": 1, "total": 3}
    assert "outputs" not in items[0]["report"]  # raw outputs stay server-side
    eid = items[0]["paused_execution_id"]
    pending = client.post(f"/api/v1/core/plans/by-execution/{eid}/resume", headers=auth).json()
    assert pending["resumed"] is False and pending["reason"] == "approval_pending"
    approval = ctx.tools.get_record(eid).approval_id
    assert (
        client.post(
            f"/api/v1/guardian/approvals/{approval}", json={"approve": True}, headers=auth
        ).status_code
        == 200
    )
    done = client.post(f"/api/v1/core/plans/{run_id}/resume", headers=auth).json()
    assert done["resumed"] is True and done["run"]["status"] == "completed"
    assert client.get("/api/v1/core/plans/nope", headers=auth).status_code == 404
    acts = [(r.action, r.outcome) for r in ctx.guardian.audit.recent(100)]
    assert ("core.plan.resume", "not_resumed") in acts and ("core.plan.resume", "ok") in acts


ROOTS_PLAN = plan(
    [
        step("s1", "math.solve", {"equations": ["x**2 - 9 = 0"], "variables": ["x"]}),
        step(
            "s2",
            "math.substitute",
            {"expression": "x**2 - 9", "values": {"x": {"$ref": "s1.result.solutions[1].x.exact"}}},
            ["s1"],
            role="verify",
        ),
    ],
    [
        {"step": "s1", "path": "result.count", "op": "equals", "value": 2},
        {"step": "s2", "path": "result.result", "op": "equals", "value": 0},
    ],
    answer_template="Roots: {s1.result.solutions[0].x.exact} and {s1.result.solutions[1].x.exact}.",
)
DOUBLE_PLAN = plan(
    [step("s1", "math.simplify", {"expression": "3 * 7"})],
    [{"step": "s1", "path": "result.exact", "op": "equals", "value": "21"}],
    answer_template="Seven times the positive root is {s1.result.exact}.",
)


def test_verified_results_are_remembered_and_given_to_the_planner_as_context(
    ctx: AppContext,
) -> None:
    """D2.4: a verified plan result is saved with provenance (plan run id); a later mission
    gets it as labelled CONTEXT (not evidence), the use is logged, the input taken from memory
    is shown on the card, and once the owner deletes the memory it is no longer offered."""
    pytest.importorskip("sympy")
    router = Router([ROOTS_PLAN, DOUBLE_PLAN, DOUBLE_PLAN])
    ctx.core.toolplanner = ToolPlanner(router, ctx.core.engines)
    sink = Sink()
    first = "Please find both roots of x squared minus nine equals zero and verify them"
    out = asyncio.run(ctx.core.handle(ChatCommand(request_id="tp-mem-1", content=first), sink))
    assert out.state is TaskState.COMPLETED
    run_id = sink.of("plan.proposed")[0]["run_id"]
    stored = ctx.core.memory.list(kinds=["task_outcome"], rule="plan_result")
    assert len(stored) == 1
    mem = stored[0]
    assert mem.epistemic == "system_record" and mem.provenance["references"]["plan_run"] == run_id
    assert "Roots: -3 and 3." in mem.content
    msgs = ctx.core.conversations.list_messages(out.conversation_id)
    card = next(m for m in msgs if m.id == out.result_message_id).metadata["toolplan"]
    assert card["remembered"] == [mem.id]
    assert ctx.core.planruns.get(run_id).data["remembered"] == [mem.id]  # type: ignore[union-attr]

    second = "Multiply the positive root of x squared minus nine that we found by seven"
    sink2 = Sink()
    out2 = asyncio.run(
        ctx.core.handle(
            ChatCommand(request_id="tp-mem-2", content=second, conversation_id=out.conversation_id),
            sink2,
        )
    )
    assert out2.state is TaskState.COMPLETED
    prompt = router.requests[1][1][0].content
    assert TP.CONTEXT_HEADER in prompt and f"[{mem.id}]" in prompt and "NOT evidence" in prompt
    run2 = ctx.core.planruns.get(sink2.of("plan.proposed")[0]["run_id"])
    assert run2 is not None
    rep = run2.public()["report"]
    assert [c["id"] for c in rep["context"]] == [mem.id]
    assert {"step": "s1", "path": "expression", "value": "3 * 7", "memory_id": mem.id} in rep[
        "memory_inputs"
    ]
    # the answer is still computed by the tool (evidence), and the use of memory is logged
    assert "Seven times the positive root is 21." in out2.text
    task2 = ctx.core.planruns.get(run2.id).task_id  # type: ignore[union-attr]
    logged = ctx.core.memory.accesses(task2)
    assert any(a.memory_id == mem.id and a.included for a in logged)

    # the owner forgets it: the next plan gets no context
    ctx.core.memory.delete(mem.id, actor="user:owner", reason="test")
    sink3 = Sink()
    asyncio.run(
        ctx.core.handle(
            ChatCommand(request_id="tp-mem-3", content=second, conversation_id=out.conversation_id),
            sink3,
        )
    )
    # (the second plan's own verified result is a new memory and may still be offered)
    assert f"[{mem.id}]" not in router.requests[2][1][0].content
    run3 = ctx.core.planruns.get(sink3.of("plan.proposed")[0]["run_id"])
    assert run3 is not None
    assert mem.id not in [c["id"] for c in run3.public()["report"]["context"]]


def test_unverified_or_refused_plans_are_not_remembered(ctx: AppContext) -> None:
    ctx.core.toolplanner = ToolPlanner(Router([PAUSING]), ctx.core.engines)
    sink = Sink()
    text = "Simplify 20 + 1, then set the living room thermostat to 21 and check its status"
    asyncio.run(ctx.core.handle(ChatCommand(request_id="tp-nomem-1", content=text), sink))
    run = ctx.core.planruns.get(sink.of("plan.proposed")[0]["run_id"])
    assert run is not None and run.paused_execution_id
    ctx.guardian.resolve(ctx.tools.get_record(run.paused_execution_id).approval_id, False, by=USER)
    assert asyncio.run(ctx.core.resume_plan(run.id))["run"]["status"] == "refused"
    assert ctx.core.memory.list(rule="plan_result") == []
    # the next plan's context never carries a "Request '…' ended as …" failure record
    assert any("ended as" in m.content for m in ctx.core.memory.list())
    ctx.core.toolplanner = ToolPlanner(Router([PAUSING]), ctx.core.engines)
    sink2 = Sink()
    asyncio.run(ctx.core.handle(ChatCommand(request_id="tp-nomem-2", content=text), sink2))
    context = sink2.of("plan.proposed")[0]["context"]
    assert not [c for c in context if "ended as" in c["content"]]


def test_memory_inputs_flag_only_numbers_absent_from_the_mission() -> None:
    ctx_items = [{"id": "m1", "content": "Answer: the root is 3."}]
    p = {"steps": [{"id": "s1", "arguments": {"expression": "3 * 7", "n": {"$ref": "s0.x"}}}]}
    assert TP.memory_inputs(p, "multiply the root by 7", ctx_items) == [
        {"step": "s1", "path": "expression", "value": "3 * 7", "memory_id": "m1"}
    ]
    assert TP.memory_inputs(p, "multiply 3 by 7", ctx_items) == []
    assert TP.with_context("m", []) == "m"


def test_the_planner_sees_registered_device_ids_and_a_guessed_id_gets_a_repair(
    ctx: AppContext,
) -> None:
    """Live failure (D2.2 e2e): the planner guessed 'living_room_thermostat'. The spec now
    lists registered ids and a wrong id is a validation error naming the valid ones."""
    port = ctx.core.engines
    (spec,) = port.specs(["home.command"])
    # every registered id reaches the prompt itself (a cut description once hid all but two)
    prompt = TP.system_prompt([spec])
    assert THERMO in prompt and "sim.hallway.front_door" in prompt
    errs = port.check_arguments(
        "home.command",
        {"device_id": "living_room_thermostat", "action": "set_setpoint", "value": 21},
    )
    assert errs and "not registered" in errs[0] and THERMO in errs[0]
    assert port.check_arguments("home.status", {"device_ids": [THERMO]}) == []


def test_agent_assignment_is_validated_and_defaulted() -> None:
    agents = {
        "mathematics": ("math.solve", "math.substitute"),
        "research": ("web.search_scholarly",),
    }
    port = Port(enabled={"math.solve", "math.substitute", "web.search_scholarly"})
    bad = TP.ToolPlan.model_validate(
        {**GOOD, "steps": [{**GOOD["steps"][0], "agent": "research"}, GOOD["steps"][1]]}
    )
    val = TP.validate(bad, port.available, port.check_arguments, agents=agents)
    assert any("agent 'research' may not run math.solve; agents that may: mathematics" in e
               for e in val.errors)  # fmt: skip
    plan = TP.assign_agents(TP.ToolPlan.model_validate(GOOD), agents)
    assert [s.agent for s in plan.steps] == ["mathematics", "mathematics"]
    assert TP.default_agent("home.command", agents) is None
    assert "Agents:" in TP.system_prompt(port.specs(["math.solve"]), agents)


def _team_plan() -> dict[str, Any]:
    return plan(
        [
            step(
                "s1",
                "science.unit_convert",
                {"value": 72, "from_unit": "km/h", "to_unit": "m/s"},
            ),
            step(
                "s2",
                "math.simplify",
                {"expression": "20 * 3"},
            ),
        ],
        [
            {"step": "s1", "path": "result.value", "op": "approx", "value": 20, "tolerance": 0.01},
            {"step": "s2", "path": "result.result.exact", "op": "equals", "value": "60"},
        ],
        answer_template="72 km/h is {s1.result.value} m/s; 20 m/s for 3 s is {s2.result.result.exact} m.",
    )


@pytest.mark.parametrize(
    ("verdict", "verified"), [("accepted", True), ("needs_review", True), ("rejected", False)]
)
def test_a_team_plan_runs_each_step_as_its_agent_and_is_reviewed(
    ctx: AppContext, verdict: str, verified: bool
) -> None:
    """D2.5: the Coordinator (planner) splits the mission across specialists; each step is
    proposed to Guardian as its agent; the Verification agent reviews the team's results and
    a rejection withdraws "verified" (it can never grant it)."""
    pytest.importorskip("sympy")
    from vector.api.app import planner_agents

    agents = planner_agents(ctx.core.agents)
    assert "mathematics" in agents and "scientific" in agents
    review = {"verdict": verdict, "issues": [], "note": f"review says {verdict}"}
    router = Router([_team_plan(), review])
    ctx.core.toolplanner = ToolPlanner(router, ctx.core.engines, agents=agents)
    sink = Sink()
    text = "Convert 72 km/h to m/s and then compute how far that goes in 3 seconds"
    out = asyncio.run(
        ctx.core.handle(ChatCommand(request_id=f"tp-team-{verdict}", content=text), sink)
    )
    steps = [e for e in sink.of("plan.step") if e["state"] == "completed"]
    assert [e["agent"] for e in steps] == ["scientific", "mathematics"], sink.events[-4:]
    (checked,) = sink.of("plan.checked")
    assert checked["team"] == ["scientific", "mathematics"]
    assert checked["review"]["verdict"] == verdict and checked["review"]["agent"] == "verification"
    assert checked["verified"] is verified
    # Guardian decided each step as its agent (not as the owner)
    actors = {(r.actor, r.action) for r in ctx.guardian.audit.recent(80)}
    assert any(a.startswith("agent:scientific") for a, _ in actors), actors
    assert any(a.startswith("agent:mathematics") for a, _ in actors)
    run = ctx.core.planruns.get(sink.of("plan.proposed")[0]["run_id"])
    assert run is not None and run.public()["report"]["review"]["verdict"] == verdict
    assert out.state is (TaskState.COMPLETED if verified else TaskState.FAILED)
    # a rejection fails the run (it is not "completed but unverified")
    assert run.public()["report"]["status"] == ("completed" if verified else "failed")
    # the review call is not reported as the planner
    assert run.public()["report"]["planned_by"]["provider"] == "gemini"


def test_a_busy_draft_is_retried_once_after_the_cool_down() -> None:
    from vector.providers.errors import ErrorKind, ProviderError

    slept: list[float] = []

    async def sleep(s: float) -> None:
        slept.append(s)

    busy = ProviderError(ErrorKind.RATE_LIMITED, "429 rate limited", provider="gemini")
    port = Port()
    tp = ToolPlanner(Router([busy, GOOD]), port, busy_retry_s=21.0, sleep=sleep)
    rep = run(tp.plan("solve x^2 = 4", actor="user:owner"))
    assert rep.status == "planned" and slept == [21.0]
    # not busy (e.g. nothing configured): no retry
    tp = ToolPlanner(Router([RuntimeError("no eligible model: not_configured")]), port,
                     busy_retry_s=21.0, sleep=sleep)  # fmt: skip
    assert run(tp.plan("solve x^2 = 4", actor="user:owner")).status == "planner_unavailable"
    assert slept == [21.0]


def test_a_memory_retrieved_twice_for_a_task_is_logged_once(ctx: AppContext) -> None:
    mem = ctx.core.memory
    mem.remember("The beam span is 4 m", actor="user:owner", kind="explicit_memory")
    items = mem.search(MemoryQuery(text="beam span", mode="keyword", limit=3))
    assert items
    ctx.core.toolplanner = ToolPlanner(Router([PAUSING]), ctx.core.engines)
    sink = Sink()
    text = "Simplify 20 + 1, then set the living room thermostat to 21 and check its status"
    out = asyncio.run(ctx.core.handle(ChatCommand(request_id="tp-dup-log", content=text), sink))
    before = len(mem.accesses(out.task_id))
    mem.log_access(out.task_id, [(items[0], True, "plan context")])
    mem.log_access(out.task_id, [(items[0], True, "chat context")])  # no IntegrityError
    assert len(mem.accesses(out.task_id)) == before + 1


def test_argument_references_are_repointed_or_unwrapped_deterministically() -> None:
    """Live (D2 acceptance): "s2.result" handed {"value": 9.0} to a number field, and
    "s2.result.numeric" missed "s2.result.result.numeric". Both are re-pointed without a model
    call, only when unique / accepted by the tool's input model, and reported as path fixes."""
    outputs = {"s1": {"result": {"value": 9.0}}, "s2": {"result": {"result": {"numeric": "4"}}}}
    moved, notes = TP.repoint_args({"v": {"$ref": "s2.result.numeric"}}, outputs)
    assert moved == {"v": {"$ref": "s2.result.result.numeric"}} and len(notes) == 1
    moved, notes = TP.unwrap_args({"v": {"$ref": "s1.result"}, "k": 3}, outputs)
    assert moved == {"v": {"$ref": "s1.result.value"}, "k": 3}
    assert notes == ["s1.result → s1.result.value"]
    # an object without a single number path is left alone
    assert TP.unwrap_args({"v": {"$ref": "s1"}}, {"s1": {"a": 1, "b": 2}})[1] == []

    class NumPort(Port):
        def check_arguments(self, tool_id: str, arguments: dict[str, Any]) -> list[str]:
            if tool_id == "math.substitute" and not isinstance(arguments.get("v"), int | float):
                return ["v: Input should be a valid number"]
            return super().check_arguments(tool_id, arguments)

    p = plan(
        [
            step("s1", "math.solve", {"equations": ["x = 9"]}),
            step("s2", "math.substitute", {"v": {"$ref": "s1.result"}}, ["s1"], role="verify"),
        ],
        [{"step": "s1", "path": "result.value", "op": "equals", "value": 9}],
        answer_template="x = {s1.result.value}",
    )
    port = NumPort(
        outputs={"math.solve": [EngineResult("completed", output={"result": {"value": 9.0}})]}
    )
    tp = ToolPlanner(Router([p]), port)
    report = run(tp.plan("m", actor="user:owner"))
    run(tp.execute(report, actor="user:owner", conversation_id="c", task_id="t"))
    assert report.status == "completed", report.steps
    assert port.calls[1] == ("math.substitute", {"v": 9.0})
    assert report.path_fixes == ["s1.result → s1.result.value"]
    assert [c.purpose for c in report.model_calls] == ["draft"]  # no repair call was needed


def test_an_answer_that_states_no_computed_result_is_not_verified() -> None:
    """Live (try e2e): "the real roots are found with count 3, and substituted values yield
    0, 0, 0" was reported verified. A final compute step must be stated through a value field."""

    def tp(template: str, steps: list[dict[str, Any]] | None = None) -> TP.ToolPlan:
        steps = steps or [
            step("s1", "math.solve", {"equations": ["x^2 = 4"]}),
            step(
                "s2", "math.substitute", {"values": {"x": {"$ref": "s1.r"}}}, ["s1"], role="verify"
            ),
        ]
        return TP.ToolPlan.model_validate(plan(steps, answer_template=template))

    bad = TP.uncovered(tp("Found with count {s1.result.count}; check {s2.result.exact}."))
    assert [c.step for c in bad] == ["s1"] and "only ['count']" in bad[0].detail
    assert TP.uncovered(tp("The roots are {s1.result.solutions}.")) == []
    assert TP.uncovered(tp("x = {s1.result.solutions[0].x.exact}")) == []
    # an intermediate compute step used by a later one need not be stated; the final one must
    chain = [
        step("s1", "math.differentiate", {"expression": "x^3"}),
        step("s2", "math.substitute", {"expression": {"$ref": "s1.d"}}, ["s1"]),
    ]
    assert TP.uncovered(tp("f'(2) = {s2.result.result.numeric}", chain)) == []
    assert [c.step for c in TP.uncovered(tp("f' = {s1.result.derivative}", chain))] == ["s2"]
    # ...except an equation's solutions, which are an answer even when a later step uses them
    # (live, D2 acceptance run 4b: f evaluated at the critical points, the points never stated)
    crit = [
        step("s1", "math.solve", {"equations": ["3*x^2 - 3 = 0"]}),
        step("s2", "math.substitute", {"values": {"x": {"$ref": "s1.r"}}}, ["s1"]),
    ]
    assert [c.step for c in TP.uncovered(tp("f at the points: {s2.result.exact}", crit))] == ["s1"]
    assert TP.uncovered(tp("x = {s1.result.solutions}; f = {s2.result.exact}", crit)) == []
    # device and lookup steps are exempt (their verification / records are the result)
    home = [step("s1", "home.list", {}), step("s2", "home.command", {"device_id": THERMO})]
    assert TP.uncovered(tp("Setpoint: {s2.verification}.", home)) == []


def test_the_same_objective_verified_again_with_another_answer_supersedes_the_old_record(
    ctx: AppContext,
) -> None:
    """Reviewer finding: a stale verified answer must not stay in memory beside a newer one."""
    from vector.memory.models import SourceRef

    src = SourceRef(source_kind="plan", conversation_id=None, task_id=None, privacy="personal")
    objective = "Compute the mean of 1, 2, 3, 4"
    ctx.core.memory.observe_plan_result(
        src, run_id="r1", objective=objective, answer="The mean is 2.5.", results=[]
    )
    ctx.core.memory.observe_plan_result(
        src, run_id="r2", objective=objective, answer="The mean is 3.", results=[]
    )
    live = [m for m in ctx.core.memory.list(rule="plan_result") if m.status == "active"]
    assert len(live) == 1 and "The mean is 3." in live[0].content
    # the same answer again reinforces instead of adding a record
    ctx.core.memory.observe_plan_result(
        src, run_id="r3", objective=objective, answer="The mean is 3.", results=[]
    )
    assert len([m for m in ctx.core.memory.list(rule="plan_result") if m.status == "active"]) == 1


def test_a_verified_device_plan_is_not_remembered(ctx: AppContext) -> None:
    device_plan = plan(
        [step("s1", "home.status", {"device_ids": [THERMO]}, role="verify")],
        [{"step": "s1", "path": "devices", "op": "nonempty"}],
        answer_template="The thermostat status was read.",
    )
    ctx.core.toolplanner = ToolPlanner(Router([device_plan]), ctx.core.engines)
    sink = Sink()
    asyncio.run(
        ctx.core.handle(
            ChatCommand(request_id="tp-home-nomem", content="Check the thermostat"), sink
        )
    )
    checked = sink.of("plan.checked")
    assert checked and checked[0]["verified"] is True, [e for e in sink.events][-5:]
    assert ctx.core.memory.list(rule="plan_result") == []


def test_an_empty_answer_template_is_not_verified() -> None:
    p = TP.ToolPlan.model_validate({**GOOD, "answer_template": ""})
    (miss,) = TP.uncovered(p)
    assert miss.step == "s1" and not miss.passed
    assert "the plan has no answer_template" in miss.detail
    # a plan of device reads or lookups only must still state something to the owner
    reads = TP.ToolPlan.model_validate(
        plan([step("s1", "home.status", {"device_ids": [THERMO]}, role="verify")])
    )
    (empty,) = TP.uncovered(reads)
    assert not empty.passed and "no answer_template" in empty.detail
    stated = TP.ToolPlan.model_validate(
        plan(
            [step("s1", "home.status", {"device_ids": [THERMO]}, role="verify")],
            answer_template="The thermostat reads {s1.devices[0].state}.",
        )
    )
    assert TP.uncovered(stated) == []


def test_a_device_setting_the_answer_never_states_is_not_verified() -> None:
    """Live (D2 acceptance, Arabic): "the thermostat was set and its status is verified" was
    reported verified for a 20 degree setpoint it never stated."""
    cmd = step("s1", "home.command", {"device_id": THERMO, "action": "set_setpoint", "value": 20})
    vague = TP.ToolPlan.model_validate(plan([cmd], answer_template="تم الضبط: {s1.verification}"))
    (miss,) = TP.unstated_settings(vague)
    assert (
        not miss.passed and "answer states no result of s1" in miss.detail and "20" in miss.detail
    )
    stated = TP.ToolPlan.model_validate(
        plan([cmd], answer_template="Set to 20 °C ({s1.verification})")
    )
    assert TP.unstated_settings(stated) == []
    # the filled answer counts: a placeholder that resolved to 21 states it
    via = TP.ToolPlan.model_validate(plan([cmd], answer_template="Set to {s0.v} °C"))
    assert TP.unstated_settings(via, "Set to 20 °C") == []
    assert len(TP.unstated_settings(via, "Set to [n/a] °C")) == 1
    # a number given as a string counts too
    as_text = step("s1", "home.command", {"device_id": THERMO, "action": "set", "value": "20"})
    assert len(TP.unstated_settings(TP.ToolPlan.model_validate(plan([as_text])))) == 1
    # "120" or "2.0" does not count as stating 20
    near = TP.ToolPlan.model_validate(plan([cmd], answer_template="Set; 120 s later it read 2.0"))
    assert len(TP.unstated_settings(near)) == 1


def test_agents_named_by_the_model_are_cleared_when_none_are_configured() -> None:
    named = TP.ToolPlan.model_validate(
        {**GOOD, "steps": [{**GOOD["steps"][0], "agent": "mathematics"}, GOOD["steps"][1]]}
    )
    assert [s.agent for s in TP.assign_agents(named, {}).steps] == [None, None]


def test_an_answer_stating_the_value_does_not_verify_a_device_command_that_failed_its_check() -> (
    None
):
    """Review note: an answer may echo the commanded number from the step's arguments; the
    tool's own verification still decides (a failed device check is never verified)."""
    cmd = step("s1", "home.command", {"device_id": THERMO, "action": "set_setpoint", "value": 20})
    p = plan(
        [cmd],
        [{"step": "s1", "path": "value", "op": "equals", "value": 20}],
        answer_template="The thermostat was set to 20 °C ({s1.verification}).",
    )
    port = Port(
        enabled={"home.command"},
        outputs={
            "home.command": [
                EngineResult("completed", output={"verification": "failed", "value": 20})
            ]
        },
    )
    tp = ToolPlanner(Router([p]), port)
    report = run(tp.plan("set the thermostat to 20", actor="user:owner"))
    assert report.status == "planned", report.validation_errors
    run(tp.execute(report, actor="user:owner", conversation_id="c", task_id="t"))
    assert "20" in report.answer
    assert report.verified is False and report.status == "failed"


def test_a_reference_written_as_text_in_an_expression_reads_the_tool_output() -> None:
    """Live (D2 acceptance run 3): ``"x^2 = s1.result.descriptive.mean"`` failed to parse."""
    outputs = {"s1": {"result": {"descriptive": {"mean": 25.0, "n": 4}}}}
    args = {"equations": ["x^2 = s1.result.descriptive.mean"], "variables": ["x"]}
    fixed, notes = TP.inline_bare_refs(args, outputs)
    assert fixed["equations"] == ["x^2 = {{s1.result.descriptive.mean}}"] and len(notes) == 1
    assert TP.resolve(fixed, outputs)["equations"] == ["x^2 = 25"]
    # a whole reference written as a string becomes a real reference (live: "{$ref: 's1…'}")
    written = {"x": "{$ref: 's1.result.descriptive.mean'}", "y": "s1.result.descriptive.n"}
    fixed2, notes2 = TP.inline_bare_refs(written, outputs)
    assert (
        fixed2
        == {
            "x": {"$ref": "s1.result.descriptive.mean"},
            "y": {"$ref": "s1.result.descriptive.n"},
        }
        and len(notes2) == 2
    )
    assert TP.resolve(fixed2, outputs) == {"x": 25.0, "y": 4}
    # tokens that do not resolve, already-inline refs and $ref objects are left alone
    same = {
        "e": "s9.result.value + 1",
        "f": "{{s1.result.descriptive.mean}}",
        "g": {"$ref": "s1.x"},
    }
    assert TP.inline_bare_refs(same, outputs) == (same, [])
    # a $ref object written as text INSIDE an expression (live: D2 acceptance run 4, mx-diag)
    eig = {
        "s1": {
            "result": {"eigen": [{"eigenvalue": {"exact": "2"}}, {"eigenvalue": {"exact": "5"}}]}
        }
    }
    expr = {"expression": '({$ref: "{{s1.result.eigen[0].eigenvalue.exact}}"}) * '
            '({"$ref": "s1.result.eigen[1].eigenvalue.exact"})'}  # fmt: skip
    fixed3, notes3 = TP.inline_bare_refs(expr, eig)
    assert TP.resolve(fixed3, eig)["expression"] == "(2) * (5)" and len(notes3) == 2
    # one that does not resolve is left as written (nothing guessed)
    bad = {"expression": '({$ref: "s1.result.nothing"}) * 2'}
    assert TP.inline_bare_refs(bad, eig) == (bad, [])


def test_equals_ignores_float_rounding_and_power_spelling_only() -> None:
    """Live (D2 acceptance run 4): 90000 vs 90000.00000000001 (mx-area) and 3*x^2 - 3 vs
    3*x**2 - 3 (mx-crit) were reported as different."""
    outs = {"s1": {"result": {"value": 9 * 10000.000000000002, "d": "3*x^2 - 3"}}}

    def chk(**kw: Any) -> TP.CheckResult:
        return TP.run_check(TP.PlanCheck(step="s1", **kw), outs)

    assert chk(path="result.value", op="equals", value=90000).passed
    assert not chk(path="result.value", op="equals", value=90000.01).passed
    assert chk(path="result.d", op="equals", value="3*x**2 - 3").passed
    assert chk(path="result.d", op="equals", value="3 * x ** 2 - 3").passed
    assert not chk(path="result.d", op="equals", value="3*(x^2 - 1)").passed  # no algebra
    two = {"s1": {"a": "x y", "b": "1 2"}}
    assert not TP.run_check(TP.PlanCheck(step="s1", path="a", op="equals", value="xy"), two).passed
    assert not TP.run_check(TP.PlanCheck(step="s1", path="b", op="equals", value=12), two).passed


def test_a_substituted_compound_value_keeps_its_precedence() -> None:
    """Review: pasted bare, -sqrt(5) before ^2 gave -5 and 1/2 after 2 / gave 1 (wrong math
    that the next tool would report as computed). Compound values are parenthesised."""
    outs = {"s1": {"solutions": ["-sqrt(5)", "sqrt(5)"], "neg": -2.0, "half": "1/2", "n": 3}}
    assert TP.resolve("{{s1.solutions[0]}}^2", outs) == "(-sqrt(5))^2"
    assert TP.resolve("{{s1.neg}}**2", outs) == "(-2)**2"
    assert TP.resolve("2 / {{s1.half}}", outs) == "2 / (1/2)"
    assert TP.resolve("x^{{s1.n}} + {{s1.solutions[1]}}", outs) == "x^3 + sqrt(5)"
    assert TP._grouped("(1/2)") == "(1/2)"
    assert TP._grouped("(a)+(b)") == "((a)+(b))"
    # the text-written form goes through the same path
    args, _ = TP.inline_bare_refs({"expr": '{$ref: "s1.neg"}^2'}, outs)
    assert TP.resolve(args["expr"], outs) == "(-2)^2"
    args, _ = TP.inline_bare_refs({"expr": "s1.neg**2"}, outs)
    assert TP.resolve(args["expr"], outs) == "(-2)**2"


def test_a_check_path_missing_only_a_unit_suffix_is_repointed() -> None:
    """Live (try e2e): a check on ``state.setpoint`` where the device reports ``setpoint_c``."""
    outputs = {"s3": {"devices": [{"state": {"setpoint_c": 21.0, "temperature_c": 19.5}}]}}
    assert TP.relocate(outputs, "s3.devices[0].state.setpoint") == "s3.devices[0].state.setpoint_c"
    # two candidates with a suffix: not unique, not guessed
    two = {"s1": {"state": {"t_c": 1.0, "t_f": 33.8}}}
    assert TP.relocate(two, "s1.state.t") is None


def test_an_overloaded_provider_is_retried_twice_with_a_long_backoff_before_busy() -> None:
    """Supervisor: 30-60 s backoff with 2 retries on overload before reporting busy."""
    from vector.providers.errors import ErrorKind, ProviderError

    slept: list[float] = []

    async def sleep(s: float) -> None:
        slept.append(s)

    def over() -> ProviderError:
        return ProviderError(ErrorKind.OVERLOADED, "503 overloaded", provider="gemini")

    port = Port()
    tp = ToolPlanner(Router([over(), over(), GOOD]), port, busy_retry_s=(30.0, 60.0), sleep=sleep)
    rep = run(tp.plan("solve x^2 = 4", actor="user:owner"))
    assert rep.status == "planned" and slept == [30.0, 60.0]
    assert [c.ok for c in rep.model_calls] == [False, False, True]
    # still busy after both retries: reported as unavailable, no third wait
    slept.clear()
    tp = ToolPlanner(Router([over(), over(), over()]), port, busy_retry_s=(30.0, 60.0), sleep=sleep)
    assert run(tp.plan("solve x^2 = 4", actor="user:owner")).status == "planner_unavailable"
    assert slept == [30.0, 60.0]


@dataclass
class TaintPort(Port):
    """Records which executions each step was declared to derive from (security audit, D2)."""

    derived: list[tuple[str, list[str]]] = field(default_factory=list)

    async def run(self, tool_id: str, arguments: dict[str, Any], **kw: Any) -> EngineResult:
        res = await super().run(tool_id, arguments)
        self.derived.append((tool_id, list(kw.get("derived_from") or [])))
        return dataclasses.replace(res, execution_id=f"ex-{len(self.derived)}")


def test_a_step_using_an_earlier_output_is_proposed_as_derived_from_it() -> None:
    # the tool service marks such a step tainted, so Guardian's tainted_action rule applies
    # (an agent's standing grant never covers it)
    port = TaintPort(outputs={"math.solve": [SOLVED], "math.substitute": [ZERO]})
    tp = ToolPlanner(Router([GOOD]), port)
    report = run(tp.plan("m", actor="user:owner"))
    run(tp.execute(report, actor="user:owner", conversation_id="c", task_id="t"))
    assert port.derived == [("math.solve", []), ("math.substitute", ["ex-1"])]


def test_after_the_model_saw_tool_outputs_every_later_step_is_derived() -> None:
    # a runtime repair shows the model sample values of completed steps (untrusted tool
    # output); the repaired plan's later steps are derived from all of them, and the flag
    # survives a save and reload (a paused run resumes tainted)
    from vector.core.planruns import report_data, report_from

    wrong = json.loads(json.dumps(GOOD))
    wrong["steps"][1]["arguments"]["values"]["x"] = {"$ref": "s1.result.roots[0]"}
    fixed = json.loads(json.dumps(GOOD))
    fixed["steps"][1]["arguments"]["values"]["x"] = 2  # no reference left
    port = TaintPort(outputs={"math.solve": [SOLVED], "math.substitute": [ZERO]})
    tp = ToolPlanner(Router([wrong, fixed]), port)
    report = run(tp.plan("m", actor="user:owner"))
    run(tp.execute(report, actor="user:owner", conversation_id="c", task_id="t"))
    assert report.outputs_seen
    assert port.derived[-1] == ("math.substitute", ["ex-1"])
    assert report_from(report_data(report)).outputs_seen


def test_busy_matches_provider_conditions_not_words_that_contain_rate() -> None:
    from vector.core.toolplanner import _busy

    assert _busy("ProviderError: 429 rate limited")
    assert _busy("provider gemini: overloaded (503)")
    assert _busy("no eligible model; 6 rejected: provider_unavailable (2)")
    assert not _busy("RoutingError: could not generate a separate moderate reply")
    assert not _busy("PermissionDenied: rate limit of approvals")


def test_a_local_only_project_raises_the_planner_route(ctx: AppContext) -> None:
    """Security audit: the tool planner ran before the project's privacy was applied, so a
    request in a project marked private / local only was planned by a hosted model at
    "personal". The project's level now applies before any planner sees the request."""
    from vector.persistence.models import ProjectCreate

    chat = {"schema_id": TP.SCHEMA_ID, "needs_tools": False, "steps": []}
    router = Router([chat])
    ctx.core.toolplanner = ToolPlanner(router, ctx.core.engines)
    project = ctx.core.conversations.create_project(
        ProjectCreate(name="Private", metadata={"privacy": "confidential"})
    )
    sink = Sink()
    asyncio.run(
        ctx.core.handle(
            ChatCommand(
                request_id="toolplan-lo-1",
                content="Please find both roots of x squared minus nine equals zero and verify them",
                project_id=project.id,
            ),
            sink,
        )
    )
    assert router.requests and all(r[0].privacy == "confidential" for r in router.requests)
    (understood,) = sink.of("task.understanding")
    assert understood["understanding"]["privacy"] == "confidential"


def test_a_local_only_request_never_starts_a_hosted_mission(ctx: AppContext) -> None:
    """Security audit: "mission: ..." went to the mission planner (hosted, web research) even
    when marked local only. A confidential request never takes the mission path."""
    from vector.core.missions import MissionLaunch

    launched: list[str] = []

    class Missions:
        async def launch(self, objective: str, *, conversation_id: str) -> MissionLaunch:
            launched.append(objective)
            return MissionLaunch("refused", error={"message": "test"})

    ctx.core.missions = Missions()  # type: ignore[assignment]
    sink = Sink()
    asyncio.run(
        ctx.core.handle(
            ChatCommand(
                request_id="mission-lo-1",
                content="mission: survey our unreleased product notes",
                privacy="confidential",
            ),
            sink,
        )
    )
    assert launched == []
    asyncio.run(
        ctx.core.handle(
            ChatCommand(request_id="mission-lo-2", content="mission: survey perovskite papers"),
            sink,
        )
    )
    assert launched == ["survey perovskite papers"]


def test_a_repair_that_lists_a_done_step_last_skips_nothing_and_asks_as_the_system() -> None:
    """Third security audit: the model read paper titles, then put the search it was talked into
    before the finished step, where it ran in the owner's name."""

    class Who(Port):
        actors: list[tuple[str, str]] = []  # noqa: RUF012

        async def run(self, tool_id: str, arguments: dict[str, Any], **kw: Any) -> EngineResult:
            self.actors.append((tool_id, kw["actor"]))
            return dataclasses.replace(await super().run(tool_id, arguments), execution_id="x")

    check = [{"step": "s1", "path": "t", "op": "approx", "value": 1}]
    first = step("s1", "web.search_scholarly", {"x": "a"})
    draft = plan(
        [first, step("s2", "math.substitute", {"x": {"$ref": "s1.nowhere"}}, ["s1"])], check
    )
    fixed = plan([step("s3", "math.substitute", {"x": "b"}),
                  step("s2", "math.substitute", {"x": "said by a title"}), first], check)  # fmt: skip
    port = Who(enabled={"web.search_scholarly", "math.substitute"},
               outputs={"web.search_scholarly": [EngineResult("completed", output={"t": 1})]})  # fmt: skip
    tp = ToolPlanner(Router([draft, fixed]), port,
                     allowlist=("web.search_scholarly", "math.substitute"))  # fmt: skip
    report = run(tp.plan("m", actor="user:owner"))
    assert report.valid, report.validation_errors
    run(tp.execute(report, actor="user:owner", conversation_id="c", task_id="t"))
    assert port.actors == [("web.search_scholarly", "user:owner"),
                           ("math.substitute", "system:plan"),
                           ("math.substitute", "system:plan")]  # fmt: skip
    assert [s.id for s in report.steps if s.status == "completed"] == ["s1", "s3", "s2"]


def test_a_plan_does_not_fail_an_analysis_by_guessing_its_finding() -> None:

    plan, errors = TP.parse(
        json.dumps(
            {
                "needs_tools": True,
                "steps": [
                    {
                        "id": "s1",
                        "purpose": "classify",
                        "tool_id": "feasibility.analyze",
                        "arguments": {"concept": "magnetic levitation hoverboard"},
                    }
                ],
                "checks": [
                    {
                        "step": "s1",
                        "path": "data.classification.class",
                        "op": "equals",
                        "value": "requires a breakthrough",
                    }
                ],
                "answer_template": "{s1.data.classification.class}",
            }
        )
    )
    assert plan is not None, errors
    assert plan.checks[0].op == "nonempty"
    known = {"s1": {"data": {"classification": {"class": "difficult"}}}}
    assert TP.run_check(plan.checks[0], known).passed
    assert not TP.run_check(plan.checks[0], {"s1": {"data": {}}}).passed
