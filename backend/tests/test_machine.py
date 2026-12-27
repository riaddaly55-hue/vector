"""The robot arm designed in one go: loads and choices by hand, chat sentences, and one full run."""

from __future__ import annotations

import importlib.util
import math
import shutil
from pathlib import Path
from typing import Any

import pytest

from vector.core.engines import read_intent


@pytest.mark.parametrize(
    ("text", "args"),
    [
        ("Design a small robot arm with 450 mm reach for a 1 kg payload",
         {"payload_kg": 1, "reach_mm": 450}),
        ("design a robot arm that can lift 2 kg with a reach of 60 cm, battery for 3 hours",
         {"payload_kg": 2, "reach_mm": 600, "hours": 3}),
        ("صمّم ذراع روبوت بمدى ٤٥٠ مم وحمولة ١ كغ", {"payload_kg": 1, "reach_mm": 450}),
        ("صمم ذراع روبوت صغيرة ترفع 500 غرام", {"payload_kg": 0.5}),
        ("صمم ذراعًا روبوتية صغيرة بمدى 450 مم وحمولة 1 كغ", {"payload_kg": 1, "reach_mm": 450}),
        ("Can you design a robot arm with 500 mm reach for 2 kg?",
         {"payload_kg": 2, "reach_mm": 500}),
        ("صمم ذراع روبوت بمدى 500 مم لحمولة 2 كجم", {"payload_kg": 2, "reach_mm": 500}),
        ("صمم ذراع روبوت ترفع 2 كيلو", {"payload_kg": 2}),
        ("design a robot arm with 450 mm reach for 1 kg with at most 0.5 mm sag",
         {"payload_kg": 1, "reach_mm": 450, "sag_mm": 0.5}),
        ("design a small robot arm with 600 mm reach", {"reach_mm": 600}),
        ("I need a robotic arm that lifts 2 kg with 0.6 m reach", {"payload_kg": 2, "reach_mm": 600}),
        ("design a robot arm for 1 kg with a quarter turn in 0.6 seconds",
         {"payload_kg": 1, "move_s": 0.6}),
        ("هل يمكنك تصميم ذراع روبوت ترفع 1 كجم؟", {"payload_kg": 1}),
        ("صمم ذراع روبوت بمدى نصف متر", {"reach_mm": 500}),
        ("design a robot arm with 450 mm reach for 1 kg with a literature search",
         {"payload_kg": 1, "reach_mm": 450, "literature": True}),
    ],
)  # fmt: skip
def test_one_sentence_asks_for_the_arm(text: str, args: dict[str, float]) -> None:
    got = read_intent(text)
    assert got is not None and got.tool_id == "machine.arm" and got.arguments == args


@pytest.mark.parametrize(
    "text",
    [
        "design a robot arm of steel for 1 kg",  # a wish the tool cannot follow
        "design a 6 axis robot arm for 1 kg",
        "design a robot arm with 2 m reach for 1 kg",
        "design a robot arm for 50 kg",
        "simulate the robot arm motion",
        "how is a robot arm for 1 kg designed?",
        "design a robot arm for 1 kg with no battery",
        "don't design a robot arm for 1 kg",
        "لا تصمم ذراع روبوت",
        "make a robot arm move 1 kg",
        "plan a robot arm move with 1 kg",
        "design a robot arm with a max weight of 2 kg",
    ],
)
def test_other_wishes_are_not_taken_for_it(text: str) -> None:
    got = read_intent(text)
    assert got is None or got.tool_id not in ("machine.arm", "forge.cad_assembly")


def test_stopping_way_and_loop_from_a_sentence() -> None:
    for text in ("stopping distance from 1.5 m/s with 4 m/s²",
                 "مسافة التوقف من سرعة 1.5 م/ث بتباطؤ 4 م/ث²"):  # fmt: skip
        got = read_intent(text)
        assert got is not None and got.tool_id == "system.stop"
        assert got.arguments == {"speed": 1.5, "brake": 4}
    got = read_intent("PID for a motor")
    assert got is not None and got.arguments["plant"] == "motor_speed"
    got = read_intent("أنماط العطل للبطارية والأسلاك")
    assert got is not None and got.arguments == {"parts": "battery, battery; wiring, wiring"}


def test_battery_and_failure_questions() -> None:
    got = read_intent("battery for a 60 W load at 24 V for 90 minutes")
    assert got is not None and got.tool_id == "system.power"
    assert got.arguments == {"loads": "load, 60", "volts": 24, "hours": 1.5}
    got = read_intent("ما حجم البطارية المطلوبة لحمل 60 واط بجهد 24 فولت لمدة 3 ساعات")
    assert got is not None and got.arguments["hours"] == 3
    got = read_intent("أنماط العطل لمحرك وعلبة تروس")
    assert got is not None and got.tool_id == "system.failures"
    assert got.arguments == {"parts": "motor, motor; gearbox, gearbox"}
    assert read_intent("fmea of a coilgun launcher battery") is None
    for other in ("what is a battery?", "battery for a drone 60 W at 24 V for 3 hours"):
        got = read_intent(other)
        assert got is None or not got.tool_id.startswith("system.")


def _context(ctx: Any) -> Any:
    from types import SimpleNamespace

    return SimpleNamespace(lab=SimpleNamespace(tools=ctx.tools), forge=object())


def _report(folder: Path) -> str:
    return next(iter(folder.rglob("report.md"))).read_text()


@pytest.fixture
def design() -> Any:
    pytest.importorskip("numpy")
    from vector.machine import arm

    metal = arm.Metal("al6061-t6", "Al 6061-T6", 68900, 2700, 276, 97, 4)
    return arm.first(arm.Need(450, 1.0, 1.0, 2.0, 0.9, 2.0), metal)


def test_beam_formula_by_hand(design: Any) -> None:
    from vector.machine import arm

    p, h, b, length = 20.0, design.height_mm, design.thick_mm, design.need.reach_mm
    inertia = b * h**3 / 12
    got = arm.beam(design, p)
    bend = p * length**3 / (3 * 68900 * inertia)
    assert bend < got["sag_mm"] < 1.01 * bend  # shear adds a little
    assert got["mpa"] == pytest.approx(p * length * h / 2 / inertia, rel=1e-6)


@pytest.mark.parametrize("reach", [300, 450, 600, 900])
@pytest.mark.parametrize("payload", [0.1, 1.0, 5.0])
def test_every_size_has_a_way_clear_of_the_base(reach: float, payload: float) -> None:
    pytest.importorskip("numpy")
    from vector.machine import arm

    metal = arm.Metal("al6061-t6", "Al 6061-T6", 68900, 2700, 276, 97, 4)
    d = arm.first(arm.Need(reach, payload, 2.0, 2.0, reach / 500, 2.0), metal)
    wide = arm.shoulder_range(d)
    assert 80 <= wide <= arm.SHOULDER
    plan = arm.pick_and_place(d)
    for stop in plan["stops"]:
        assert abs(stop["upper_arm"]) < wide and 0 <= stop["forearm"] <= arm.ELBOW
        x, z = arm.tip(d, stop["upper_arm"], stop["forearm"])
        assert z == pytest.approx(stop["z_mm"]) and x == pytest.approx(plan["far_mm"])


def test_heat_counts_every_loss_and_picks_a_larger_drive() -> None:
    pytest.importorskip("numpy")
    from vector.machine import arm

    drive, load = arm.DRIVES[2], {"hold_nm": 10.0, "inertia": 0.5}
    w = arm.warmth(drive, load, 100.0, 1.0, 6.0)
    turn, cycle, top = math.pi / 2, 1.5, math.pi / 2 / (2 / 3)
    kick = 0.5 * 0.5 * top**2
    assert w["gear_w"] == pytest.approx((10 * turn * 0.25 + kick * (0.25 + 0.2)) / cycle)
    assert w["idle_w"] == pytest.approx(0.045 * 0.2 * turn * 100 / cycle)
    # what the surface gives off at that temperature is what comes in
    area, t = arm.surface(drive), w["housing_c"]
    from vector.systems.heat import SIGMA, convection

    lost = area * ((t - 25) * convection(t, 25, 0.095, 0)
                   + 0.85 * SIGMA * ((t + 273.15) ** 4 - 298.15**4))  # fmt: skip
    assert lost == pytest.approx(6 + w["gear_w"] + w["idle_w"], rel=1e-3)
    metal = arm.Metal("al6061-t6", "Al 6061-T6", 68900, 2700, 276, 97, 4)
    big = arm.first(arm.Need(900, 5.0, 1.0, 2.0, 1.8, 2.0), metal)
    assert big.shoulder.diameter_mm == 100
    with pytest.raises(ValueError, match="no drive"):
        arm.first(arm.Need(900, 5.0, 0.6, 2.0, 1.8, 2.0), metal)


def test_the_stand_in_load_is_never_too_small(design: Any) -> None:
    """Against the sag of every weight by itself (textbook cantilever)."""
    from vector.machine import arm

    ln = design.need.reach_mm * 1e-3
    sag = moment = 0.0
    for _, k, a in arm.masses(design):
        f = k * arm.G
        moment += f * a
        sag += f * a * a * (3 * ln - a) / 6 if a <= ln else f * (ln**2 * (3 * a - ln) / 6)
    p = arm.tip_load(design)
    assert p * ln >= moment and p * ln**3 / 3 >= sag
    assert p * ln <= 1.1 * moment
    way = arm.way_of(design)
    w = arm.speed(design.need.move_s)[0]
    assert way["far_m"] > ln and way["speed"] > w * math.sqrt(2) * way["far_m"]


def test_parts_list_adds_up(design: Any) -> None:
    from vector.machine import arm

    table = arm.csv([{"item": 'a "b", c', "qty": 2, "what": "x", "kg": 1, "usd": 3, "how": "y"}])
    assert '"a ""b"", c"' in table and table.strip().endswith("total,,,2.000,6.00,")


@pytest.mark.skipif(
    any(importlib.util.find_spec(m) is None for m in ("cadquery", "ezdxf", "mujoco", "control"))
    or shutil.which("ccx") is None,
    reason="needs CAD, CalculiX and MuJoCo",
)
@pytest.mark.anyio
async def test_the_whole_chain(ctx: Any) -> None:
    import asyncio

    from vector.tools import machine

    first = asyncio.create_task(ctx.tools.submit("machine.arm", {}, actor="user:owner"))
    await asyncio.sleep(1)
    with pytest.raises(machine.ToolError) as late:
        await machine._arm(machine.ArmArgs(), _context(ctx))
    rec = await first
    assert rec.status == "completed", rec.error
    out = rec.result["output"]
    d = out["data"]
    checks = {c["key"]: c for c in d["checks"]}
    assert late.value.code == "busy"  # a second design does not take the other place for tools
    assert d["ok"], [c for c in d["checks"] if not c["ok"]]
    assert len(checks) == len(d["checks"]) == 17  # each check is named once
    assert [s["key"] for s in d["stages"]] == [
        "sources", "material", "sizing", "cad", "drives", "motion", "control", "power", "heat",
        "person", "failures", "workshop",
    ]  # fmt: skip
    text = next(s["text"] for s in d["stages"] if s["key"] == "person")
    assert "has no such device" in text and "cannot touch" not in text
    assert checks["hold"]["value"] < 1  # solver against the lever sum, %
    assert sum(b["qty"] * b["kg"] for b in d["bom"]) == pytest.approx(d["mass_kg"], rel=1e-3)
    assert sum(b["qty"] * b["usd"] for b in d["bom"]) == pytest.approx(d["cost_usd"], rel=1e-3)
    assert math.isfinite(d["mass_kg"]) and 3 < d["mass_kg"] < 9
    folder = Path(ctx.settings.data_dir)
    assert "Aluminium 6061" in _report(folder)
    # every tool ran as a call of its own, in the owner's name, and is kept
    for stage in d["stages"]:
        for call in stage["calls"]:
            if call.get("id"):
                assert ctx.tools.view(call["id"])["status"] == call["status"]


@pytest.mark.anyio
async def test_literature_waits_for_the_owner_and_is_taken_back(monkeypatch: Any) -> None:
    from types import SimpleNamespace

    from vector.tools import machine

    asked: list[Any] = []

    class Tools:
        status = "awaiting_approval"

        async def submit(self, tool: str, args: Any, **_k: Any) -> Any:
            asked.append((tool, args))
            return self.get_record("x")

        def get_record(self, _id: str) -> Any:
            done = {"output": {"results": [{"title": "T", "url": "u", "published": "2020"}]}}
            return SimpleNamespace(
                id="x", status=self.status, error=None,
                result=done if self.status == "completed" else None,
            )  # fmt: skip

        def withdraw(self, _id: str, why: str) -> None:
            asked.append(why)

    monkeypatch.setattr(machine, "PATIENCE", 0.0)
    for status, word in (("awaiting_approval", "nobody allowed"), ("completed", "1 titles")):
        tools = Tools()
        run: Any = SimpleNamespace(
            finished=True,
            ctx=SimpleNamespace(
                lab=SimpleNamespace(tools=tools), actor="user:owner", execution_id="e",
                cancel=SimpleNamespace(is_set=lambda: False),
            ),
        )  # fmt: skip
        tools.status = status
        s: dict[str, Any] = {"calls": [], "status": "done", "text": ""}
        await machine._literature(run, s)
        assert word in s["text"]
    assert "finished without it" in asked[1] and len(asked) == 3
    # the search takes exactly these arguments
    from vector.tools.scholarly import ScholarArgs

    ScholarArgs.model_validate(asked[0][1])
