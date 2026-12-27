"""Core engine selection: the Core recognises an engine operation and runs it through the tool
service (Guardian decides), replying with the engine's own result and verification.

The integration tests run the real scientific tools (sympy) through the real tool service; no
model is selected or called, so they are evidence of the rules path, not of a model conversation.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from vector.api.app import AppContext
from vector.core import engines as E
from vector.core.lifecycle import TaskState
from vector.core.orchestrator import ChatCommand

pytest.importorskip("sympy")


class Sink:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    async def __call__(self, event: dict[str, Any]) -> None:
        self.events.append(event)

    def of(self, kind: str) -> list[dict[str, Any]]:
        return [e for e in self.events if e["type"] == kind]


def _say(ctx: AppContext, sink: Sink, rid: str, text: str) -> Any:
    return asyncio.run(ctx.core.handle(ChatCommand(request_id=rid, content=text), sink))


# ---- recognition ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "tool", "key", "value"),
    [
        ("solve x^2 - 5x + 6 = 0", "math.solve", "equations", ["x**2 - 5*x + 6 = 0"]),
        ("Solve for y: 2*y + 3 = 7", "math.solve", "variables", ["y"]),
        ("حل x^2 - 4 = 0", "math.solve", "equations", ["x**2 - 4 = 0"]),
        ("differentiate sin(x)*x^2", "math.differentiate", "variable", "x"),
        ("derivative of t^3 with respect to t", "math.differentiate", "variable", "t"),
        ("اشتق x^3", "math.differentiate", "expression", "x**3"),
        ("integrate x^2 from 0 to 3", "math.integrate", "upper", "3"),
        ("factor x^2 - 1", "math.simplify", "mode", "factor"),
        ("expand (x+1)^2", "math.simplify", "mode", "expand"),
        ("what is 2^10 + 3", "math.simplify", "expression", "2**10 + 3"),
        ("احسب 7*6", "math.simplify", "expression", "7*6"),
    ],
)
def test_recognises_engine_operations(text: str, tool: str, key: str, value: Any) -> None:
    intent = E.read_intent(text)
    assert intent is not None, text
    assert intent.tool_id == tool
    assert intent.arguments[key] == value


@pytest.mark.parametrize(
    "text",
    [
        "what is the capital of France",
        "solve my problem with the printer",
        "what is x + 1",  # a free variable: nothing to evaluate
        "integrate the new module into the build",
        "factor in the delivery time",
        "hello",
        "",
    ],
)
def test_leaves_prose_to_the_ordinary_chat(text: str) -> None:
    assert E.read_intent(text) is None


def test_reply_carries_the_engine_result_and_verification() -> None:
    intent = E.read_intent("solve x^2 - 5x + 6 = 0")
    assert intent is not None
    res = E.EngineResult(
        "completed", {"text": "x = 2, x = 3", "verification": {"status": "verified"}}
    )
    text = E.reply(intent, res, "en")
    assert "x = 2, x = 3" in text and "Verification: verified" in text and "math.solve" in text
    assert "التحقق" in E.reply(intent, res, "ar")


# ---- through the Core and the real tool service --------------------------------------------


def test_core_solves_through_the_tool_service(ctx: AppContext) -> None:
    assert ctx.core.engines is not None
    sink = Sink()
    out = _say(ctx, sink, "req-eng-01", "solve x^2 - 5x + 6 = 0")
    assert out.state is TaskState.COMPLETED, out.error
    assert sink.of("engine.intent")[0]["tool_id"] == "math.solve"
    assert "2" in out.text and "3" in out.text
    done = sink.of("chat.complete")[-1]
    assert done["stop_reason"] == "rules"
    names = {c["name"]: c["status"] for c in done["verification"]["checks"]}
    assert names["engine_verification"] == "passed"

    # the execution is a normal, audited tool execution
    with ctx.db.read() as uow:
        msgs = list(uow.messages.list(out.conversation_id, after_seq=0, limit=10))
    answer = msgs[-1]
    assert answer.metadata["kind"] == "engine.result"
    assert answer.metadata["generated_by"].endswith("(not a model)")
    rec = ctx.tools.get_record(answer.metadata["execution_id"])
    assert rec is not None and rec.status == "completed" and rec.tool_id == "math.solve"
    sols = rec.result["output"]["result"]["solutions"]
    assert sorted(s["x"]["exact"] for s in sols) == ["2", "3"]
    assert "x = 2; x = 3" in out.text or "x = 3; x = 2" in out.text
    assert "symbolically_verified" in out.text


def test_core_differentiates_in_arabic(ctx: AppContext) -> None:
    sink = Sink()
    out = _say(ctx, sink, "req-eng-02", "اشتق x^3")
    assert out.state is TaskState.COMPLETED, out.error
    assert "derivative = 3*x^2" in out.text
    assert "المحرك" in out.text


def test_a_failed_engine_call_blocks_with_the_reason(ctx: AppContext) -> None:
    sink = Sink()
    # parses as maths but the solver rejects it: the Core reports, it does not invent a result
    out = _say(ctx, sink, "req-eng-03", "solve x = = 2")
    assert out.state is TaskState.BLOCKED, out.text
    assert "did not complete" in out.text
    assert not sink.of("chat.complete")


def test_awaiting_approval_is_reported_not_bypassed(ctx: AppContext) -> None:
    class Waiting:
        def available(self, tool_id: str) -> bool:
            return True

        async def run(self, tool_id: str, arguments: dict[str, Any], **_: Any) -> E.EngineResult:
            return E.EngineResult("awaiting_approval", execution_id="exe-1")

    ctx.core.engines = Waiting()
    sink = Sink()
    out = _say(ctx, sink, "req-eng-04", "solve x + 1 = 2")
    assert out.state is TaskState.BLOCKED
    assert "waiting for your approval" in out.text and "exe-1" in out.text


def test_disabled_tools_fall_back_to_the_ordinary_path(ctx: AppContext) -> None:
    assert ctx.core.engines is not None
    ctx.core.engines.enabled = False  # type: ignore[attr-defined]
    sink = Sink()
    _say(ctx, sink, "req-eng-05", "solve x + 1 = 2")
    assert not sink.of("engine.intent")


# ---- CAD and dataset engines --------------------------------------------------------------


def test_recognises_plates_and_datasets_and_leaves_prose() -> None:
    i = E.read_intent("make a 120x80x8 mm plate with 4 holes of 10 mm at 25 mm pitch")
    assert i is not None and i.tool_id == "geometry.cad_plate"
    assert i.arguments == {
        "requirements": {
            "length": 120.0,
            "width": 80.0,
            "thickness": 8.0,
            "unit": "mm",
            "hole_count": 4,
            "hole_diameter": 10.0,
            "pitch": 25.0,
        },
        "include_buffers": True,
    }
    ar = E.read_intent("اصنع لوحًا 100×60×5 مم فيه 3 ثقوب بقطر 8 بتباعد 30")
    assert ar is not None and ar.arguments["requirements"]["pitch"] == 30.0
    d = E.read_intent("analyse dataset data/run.csv")
    assert d is not None and d.arguments == {"path": "data/run.csv"}
    assert E.read_intent("analyze ../secret.csv") is None
    for prose in ("make a sandwich", "analyse the market trends", "build a plate rack"):
        assert E.read_intent(prose) is None


def test_core_builds_a_plate_and_reports_the_mesh_check(ctx: AppContext) -> None:
    sink = Sink()
    out = _say(
        ctx, sink, "req-eng-06", "make a 120x80x8 mm plate with 4 holes of 10 mm at 25 mm pitch"
    )
    assert out.state is TaskState.COMPLETED, out.text
    assert sink.of("engine.intent")[0]["tool_id"] == "geometry.cad_plate"
    assert "volume 74302.8439 mm³" in out.text and "Verification: valid" in out.text
    # nothing was exported: no file in the workspace
    root = ctx.settings.resolved_workspace_roots[0]
    assert not list(root.glob("plate*"))


def test_core_analyses_a_workspace_dataset(ctx: AppContext) -> None:
    import random

    rnd = random.Random(3)  # noqa: S311 - a reproducible test table, not a secret
    root = ctx.settings.resolved_workspace_roots[0]
    root.mkdir(parents=True, exist_ok=True)
    rows = ["x,y,z"]
    for _ in range(60):
        x = rnd.uniform(0, 10)
        rows.append(f"{x:.3f},{2 * x + rnd.gauss(0, 1):.3f},{rnd.gauss(0, 1):.3f}")
    (root / "planted.csv").write_text("\n".join(rows))
    sink = Sink()
    out = _say(ctx, sink, "req-eng-07", "analyse dataset planted.csv")
    assert out.state is TaskState.COMPLETED, out.text
    assert "y tends to increase as x increases" in out.text
    assert "proposed, untested" in out.text


# ---- smart home ---------------------------------------------------------------------------

_DEVICES = [
    {"id": "sim.living_room.light", "name": "Living room ceiling light", "room_id": "living_room",
     "device_class": "light", "capabilities": [{"kind": "switch"}, {"kind": "dimmer"}]},
    {"id": "sim.hallway.light", "name": "Hallway light", "room_id": "hallway",
     "device_class": "light", "capabilities": [{"kind": "switch"}]},
    {"id": "sim.living_room.thermostat", "name": "Living room thermostat",
     "room_id": "living_room", "device_class": "thermostat",
     "capabilities": [{"kind": "switch"}, {"kind": "thermostat"}]},
    {"id": "sim.hallway.front_door", "name": "Front door lock", "room_id": "hallway",
     "device_class": "lock", "capabilities": [{"kind": "lock"}]},
    {"id": "sim.bedroom.blind", "name": "Bedroom blind", "room_id": "bedroom",
     "device_class": "cover", "capabilities": [{"kind": "cover"}]},
]  # fmt: skip


@pytest.mark.parametrize(
    ("text", "device", "action", "value"),
    [
        ("turn on the living room light", "sim.living_room.light", "turn_on", None),
        ("switch the hallway light off", "sim.hallway.light", "turn_off", None),
        ("lock the front door", "sim.hallway.front_door", "lock", None),
        ("close the bedroom blind", "sim.bedroom.blind", "close", None),
        ("set the thermostat to 21 degrees", "sim.living_room.thermostat", "set_setpoint", 21.0),
        ("set the living room light to 40%", "sim.living_room.light", "set_brightness", 40.0),
        ("شغّل ضوء الصالة", "sim.living_room.light", "turn_on", None),
        ("أطفئ ضوء الممر", "sim.hallway.light", "turn_off", None),
        ("اقفل الباب الأمامي", "sim.hallway.front_door", "lock", None),
    ],
)
def test_resolves_home_commands_against_the_device_list(
    text: str, device: str, action: str, value: float | None
) -> None:
    intent = E.read_intent(text)
    assert intent is not None and intent.tool_id == "home.command" and intent.target, text
    resolved, candidates = E.resolve_device(intent, _DEVICES)
    assert resolved is not None, (text, candidates)
    assert resolved.arguments["device_id"] == device
    assert resolved.arguments["action"] == action
    assert resolved.arguments.get("value") == value


def test_home_commands_ask_when_ambiguous_and_ignore_non_devices() -> None:
    intent = E.read_intent("turn on the light")
    assert intent is not None
    resolved, candidates = E.resolve_device(intent, _DEVICES)
    assert resolved is None
    assert {c["id"] for c in candidates} == {"sim.living_room.light", "sim.hallway.light"}
    # a device noun with no such device: nothing to resolve (the ordinary chat answers)
    fan = E.read_intent("turn on the fan")
    assert fan is not None and E.resolve_device(fan, _DEVICES) == (None, [])
    # no device noun at all: not a smart-home command
    for prose in ("open the research workspace", "turn off notifications", "close the deal"):
        assert E.read_intent(prose) is None, prose


def test_core_turns_on_a_simulated_light_through_guardian(ctx: AppContext) -> None:
    sink = Sink()
    out = _say(ctx, sink, "req-eng-08", "turn on the living room light")
    assert out.state is TaskState.COMPLETED, out.text
    intent = sink.of("engine.intent")[0]
    assert intent["tool_id"] == "home.command"
    assert intent["arguments"] == {"device_id": "sim.living_room.light", "action": "turn_on"}
    assert "Living room ceiling light: on = True" in out.text
    assert "SIMULATED" in out.text and "Verification: verified" in out.text
    # both the lookup and the command are ordinary audited tool executions
    with ctx.db.read() as uow:
        msgs = list(uow.messages.list(out.conversation_id, after_seq=0, limit=10))
    rec = ctx.tools.get_record(msgs[-1].metadata["execution_id"])
    assert rec is not None and rec.tool_id == "home.command" and rec.status == "completed"


def test_core_does_not_unlock_without_approval(ctx: AppContext) -> None:
    sink = Sink()
    out = _say(ctx, sink, "req-eng-09", "unlock the front door")
    assert out.state is TaskState.BLOCKED, out.text
    assert "waiting for your approval" in out.text
    assert not sink.of("chat.complete")


def test_core_asks_which_light_when_two_match(ctx: AppContext) -> None:
    sink = Sink()
    out = _say(ctx, sink, "req-eng-10", "turn on the light")
    assert out.state is TaskState.WAITING_FOR_CLARIFICATION, out.text
    assert "Living room ceiling light" in out.text and "Hallway light" in out.text
    assert not sink.of("engine.intent")


@pytest.mark.parametrize(
    ("text", "action", "args"),
    [
        ("What is the range of motion of the knee?", "rom", {"joint": "knee"}),
        ("ما مدى حركة الركبة؟", "rom", {"joint": "knee"}),
        ("arm reach envelope of a 1.80 m person", "reach", {"height_m": 1.8}),
        (
            "shoulder moment holding 5 kg at 90° for a 80 kg person 1.75 m tall",
            "shoulder_load",
            {"payload_kg": 5.0, "shoulder_flexion_deg": 90.0, "mass_kg": 80.0},
        ),
        ("centre of mass of a standing person", "pose", {}),
        ("body segment masses for a 80 kg person", "segments", {"mass_kg": 80.0}),
    ],
)
def test_body_model_requests_route_to_the_body_tool(
    text: str, action: str, args: dict[str, Any]
) -> None:
    intent = E.read_intent(text)
    assert intent is not None and intent.tool_id == "forge.body", text
    assert intent.arguments["action"] == action
    assert args.items() <= intent.arguments.items()


@pytest.mark.parametrize(
    "text",
    [
        "the robot arm reach envelope",
        "what is a body of water",
        "shoulder load on the crane boom",
        "material properties of PLA",
        # review probes: firmware ROM, multibody centres of mass, mechanical shoulders, hinges
        "How much ROM does the ATmega328P have?",
        "store the lookup table in ROM on the microcontroller",
        "compute the center of mass of a rigid body",
        "centre of mass of each body of the double pendulum",
        "center of mass of the car body",
        "shoulder load on the shaft",
        "bearing shoulder load for a 20 mm shaft",
        "range of motion of the hinge",
        "range of motion of the servo",
        "the SCARA arm reach envelope",
        "keep the e-stop within arm's reach",
        "segment lengths of the polyline",
        "ما مدى حركة المركبة؟",
        "مدى حركة المفصلة",
        "range of motion of the robot shoulder joint",
        "reach envelope of the arm",
    ],
)
def test_machines_and_unrelated_text_do_not_use_the_body_model(text: str) -> None:
    intent = E.read_intent(text)
    assert intent is None or intent.tool_id != "forge.body", text


@pytest.mark.parametrize(
    ("text", "args"),
    [
        ("simulate a double pendulum", {"kind": "benchmark"}),
        ("حاكِ بندولاً مزدوجاً", None),
        ("محاكاة بندول مزدوج", {"benchmark": {"name": "double_pendulum"}}),
        ("simulate a simple pendulum", {"benchmark": {"name": "pendulum"}}),
        (
            "period of a 2 m pendulum at 60 degrees",
            {"benchmark": {"name": "pendulum", "length_m": 2.0, "amplitudes_deg": [60.0]}},
        ),
        ("زمن دورة البندول", {"benchmark": {"name": "pendulum"}}),
        ("slider-crank kinematics", {"benchmark": {"name": "slider_crank"}}),
        (
            "simulate a slider crank at 300 rpm",
            {"benchmark": {"name": "slider_crank", "rpm": 300.0}},
        ),
        ("holding torques of the robot arm", {"benchmark": {"name": "arm_statics"}}),
        ("عزم المفاصل لذراع الروبوت", {"benchmark": {"name": "arm_statics"}}),
        ("simulate the robot arm motion in MuJoCo", {"kind": "assembly", "analysis": "simulate"}),
        ("محاكاة ذراع الروبوت", {"kind": "assembly"}),
    ],
)
def test_multibody_requests_route_to_mujoco(text: str, args: dict[str, Any] | None) -> None:
    intent = E.read_intent(text)
    if args is None:  # an Arabic inflection the rules do not cover goes to the planner
        assert intent is None or intent.tool_id == "forge.multibody", text
        return
    assert intent is not None and intent.tool_id == "forge.multibody", text
    assert args.items() <= intent.arguments.items()
    assert intent.summary["en"] and intent.summary["ar"]


@pytest.mark.parametrize(
    "text",
    [
        # body-model wording stays with the body model
        "range of motion of the knee",
        "ما مدى حركة الركبة؟",
        "shoulder moment holding 5 kg at 90° for a 80 kg person 1.75 m tall",
        "centre of mass of a standing person",
        "joint torques of a person lifting a box",
        # FEA wording stays with FEA
        "FEA of a steel cantilever",
        "stress in the robot arm link",
        "deflection of the robot arm under load",
        # CAD assembly wording stays with CAD
        "design a robot arm assembly and export STEP",
        # questions and unrelated text go to the model
        "explain the double pendulum",
        "what is a slider-crank?",
        "who invented the pendulum",
        "the pendulum of my clock is broken",
        "centre of mass of each body of the double pendulum",
        "torque of the robot arm motor",
        "do not simulate the robot arm motion",
        "how does a slider crank work",
    ],
)
def test_multibody_does_not_take_other_requests(text: str) -> None:
    intent = E.read_intent(text)
    assert intent is None or intent.tool_id != "forge.multibody", text


def test_the_squat_preset_is_balanced_and_inside_the_typical_ranges() -> None:
    from vector.forge import body as B

    intent = E.read_intent("centre of mass of a person in a squat")
    assert intent is not None and intent.arguments["action"] == "pose"
    p = B.pose(1.75, 70, intent.arguments["angles"])
    assert p["com_over_foot"] and not p["warnings"]


@pytest.mark.parametrize(
    ("text", "concept"),
    [
        (
            "Analyse the feasibility of a palm-sized fusion power source.",
            "palm-sized fusion power source",
        ),
        ("feasibility of a personal flight pack", "personal flight pack"),
        ("Is a gesture-controlled holographic display feasible?", None),
        ("حلل جدوى جهاز طيران شخصي", "جهاز طيران شخصي"),
    ],
)
def test_feasibility_questions_run_the_principle_models(text: str, concept: str | None) -> None:
    intent = E.read_intent(text)
    assert intent is not None and intent.tool_id == "feasibility.analyze"
    assert intent.arguments["concept"] == (concept or "gesture-controlled holographic display")


@pytest.mark.parametrize(
    "text",
    [
        "what is the feasibility of this plan?",
        "feasibility of the project",
        "is it feasible?",
        "is it possible to integrate x^2?",
        "Assess the feasibility of a drone, then simulate it",
        "are we feasible",
        "is a marathon in three hours feasible?",
        "is a two-state solution feasible",
        "Is a merger with our competitor feasible?",
        "جدوى فتح مطعم في عمان",
    ],
)
def test_vague_or_multi_step_feasibility_stays_with_the_core(text: str) -> None:
    intent = E.read_intent(text)
    assert intent is None or intent.tool_id != "feasibility.analyze"


@pytest.mark.parametrize(
    "text",
    [
        "Size a multirotor for a 100 kg payload with 8 rotors and fly it with motor 1 failing",
        "Simulate a 12 kg lift-plus-cruise VTOL flying 500 m",
        "Hover endurance of a 2 kg quadcopter on 80 Wh",
        "احسب تصميم طائرة متعددة المراوح لحمولة 20 كغ",
    ],
)
def test_flight_requests_reach_the_planner_with_the_flight_tools(text: str) -> None:
    from vector.core.orchestrator import wants_tools
    from vector.core.toolplan import PLANNER_TOOLS

    assert wants_tools(text)
    assert {"flight.design", "flight.simulate", "flight.vtol", "flight.hover"} <= set(PLANNER_TOOLS)


@pytest.mark.parametrize(
    ("text", "tool", "args"),
    [
        (
            "Size a multirotor for a 100 kg payload with 8 rotors of 1.6 m diameter and 10 minutes "
            "of hover.",
            "flight.design",
            {"payload_kg": 100, "rotors": 8, "rotor_diameter_m": 1.6, "endurance_min": 10},
        ),
        (
            "احسب تصميم طائرة متعددة المراوح لحمولة 20 كغ مع 6 مراوح لمدة 12 دقيقة",
            "flight.design",
            {"payload_kg": 20, "rotors": 6, "endurance_min": 12},
        ),
        (
            "Simulate a hexacopter with motor 3 failing at 8 s",
            "flight.simulate",
            {"rotors": 6, "fail_motor": 2, "fail_time_s": 8},
        ),
        ("simulate a 2 kg quadrotor with LQR", "flight.simulate", {"mass_kg": 2, "rotors": 4}),
        (
            "Simulate a 12 kg lift-plus-cruise VTOL flying 500 m at 20 m/s with a 5 m/s vertical "
            "gust.",
            "flight.vtol",
            {"mass_kg": 12, "distance_m": 500, "cruise_ms": 20, "gust_ms": 5},
        ),
    ],
)
def test_one_step_flight_requests_run_without_a_model(text: str, tool: str, args: dict) -> None:
    from vector.tools import builtin_tools

    intent = E.read_intent(text)
    assert intent is not None and intent.tool_id == tool
    assert {k: intent.arguments.get(k) for k in args} == args
    model = next(t for t in builtin_tools() if t.definition.id == tool)
    assert model.input_model(**intent.arguments)


@pytest.mark.parametrize(
    "text",
    [
        "Size a multirotor for a 100 kg payload with 8 rotors, then fly it with motor 1 failing",
        "Simulate a quadrotor with a 6 m/s gust at 10 s",  # a gust is not a motor failure
        "Simulate a quadrotor with a motor failure",  # when?
        "Simulate a quadrotor carrying 3 boxes",
        "design a drone",  # no payload
        "How does a quadrotor fly?",
        "Simulate a drone with 5 rotors",
        "Simulate a quadrotor with motor 6 failing at 5 s",
        "is it legal to fly a quadcopter over people?",
        "Can I fly with my drone on Emirates?",
        "write a story about a boy who learns to fly a drone",
        "write a python script to simulate a quadrotor",
        "summarize this paper: drones fly over the fields and simulate birds",
        "do not simulate a quadrotor",
        "Don't simulate a quadrotor",
        "fly my drone to the garden",
        "turn on the drone and fly it",
        "design a landing page for a drone with a 5 kg payload",
        "design a drone frame in CAD for a 2 kg payload",
        "simulate a quadrotor in strong wind",
        "simulate a quadrotor with a gust",
        "simulate a quadrotor with a payload",
    ],
)
def test_flight_requests_it_cannot_fully_read_go_to_the_planner(text: str) -> None:
    intent = E.read_intent(text)
    assert intent is None or not intent.tool_id.startswith("flight.")


def test_recognisers_stay_fast_on_hostile_text() -> None:
    """Audit of 2026-12-22: 1000 spaces or 16000 digits stalled the event loop for over 15 s."""
    import time

    for text in (
        "is" + " " * 5000 + "x",
        "is" + " " * 590 + "x",
        "is " + "a " * 290 + "x",
        "simulate quadrotor " + "1" * 16000,
        "simulate quadrotor " + "1" * 570,
        "size a drone " + "1 " * 290,
        "feasibility of " + " a" * 280,
        "is" + " " * 100_000 + "1" * 100_000,
    ):
        t0 = time.process_time()
        E.read_intent(text)
        assert time.process_time() - t0 < 0.5, text[:30]
