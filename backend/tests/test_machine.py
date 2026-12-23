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
    ],
)
def test_other_wishes_are_not_taken_for_it(text: str) -> None:
    got = read_intent(text)
    assert got is None or got.tool_id != "machine.arm"


def test_battery_and_failure_questions() -> None:
    got = read_intent("battery for a 60 W load at 24 V for 90 minutes")
    assert got is not None and got.tool_id == "system.power"
    assert got.arguments == {"loads": "load, 60", "volts": 24, "hours": 1.5}
    got = read_intent("ما حجم البطارية المطلوبة لحمل 60 واط بجهد 24 فولت لمدة 3 ساعات")
    assert got is not None and got.arguments["hours"] == 3
    got = read_intent("أنماط العطل لمحرك وعلبة تروس")
    assert got is not None and got.tool_id == "system.failures"
    assert got.arguments == {"parts": "motor, motor; gearbox, gearbox"}
    for other in ("what is a battery?", "battery for a drone 60 W at 24 V for 3 hours"):
        got = read_intent(other)
        assert got is None or not got.tool_id.startswith("system.")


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
    rec = await ctx.tools.submit("machine.arm", {}, actor="user:owner")
    assert rec.status == "completed", rec.error
    out = rec.result["output"]
    d = out["data"]
    checks = {c["key"]: c for c in d["checks"]}
    assert d["ok"], [c for c in d["checks"] if not c["ok"]]
    assert len(checks) == len(d["checks"]) == 18  # each check is named once
    assert [s["key"] for s in d["stages"]] == [
        "sources", "material", "sizing", "cad", "drives", "motion", "control", "power", "heat",
        "person", "failures", "workshop",
    ]  # fmt: skip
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
