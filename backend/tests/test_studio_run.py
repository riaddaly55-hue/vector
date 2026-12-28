"""``machine.studio``: the six-axis arm of the studio through the whole chain (Directive #5 item H).

The numbers come from a small made-up twin file with textbook answers; the tool's stages run with
stand-ins for the solvers. A run with the real ones is in docs/verification/d5/one-request/."""

from __future__ import annotations

import math
from typing import Any

import pytest
from pydantic import ValidationError

from vector.machine import studio as plan
from vector.tools.studio import StudioArgs, _arabic, _mounted


def _twin(limit: float = 0.5) -> dict[str, Any]:
    """A mast that turns about z and an arm of 1 kg whose middle is 0.2 m from its hinge."""
    mast = {"name": "J1", "type": "hinge", "axis": [0, 0, 1], "pos": [0, 0, 0]}
    hinge = {"name": "J2", "type": "hinge", "axis": [0, 1, 0], "pos": [0, 0, 0.3]}
    still = [0.001, 0.001, 0.001, 0, 0, 0]
    box = {"type": "box", "size": [0.02, 0.02, 0.2], "pos": [0, 0, 0.5]}
    bodies: list[dict[str, Any]] = [
        {"name": "base", "inertial": {"mass": 5, "pos": [0, 0, 0], "inertia": still}, "geoms": []},
        {"name": "mast", "parent": "base", "joint": mast, "geoms": [],
         "inertial": {"mass": 2, "pos": [0, 0, 0.15], "inertia": still}},
        {"name": "arm", "parent": "mast", "joint": hinge, "geoms": [box],
         "inertial": {"mass": 1, "pos": [0, 0, 0.5], "inertia": still}},
    ]  # fmt: skip
    links = [
        {"joint": None},
        *({"joint": j, "drive_has_gears": False, "torque_limit_nm": limit,
           "drive_inertia_kg_m2": 1e-5, "axis_inertia_kg_m2": 0.05} for j in ("J1", "J2")),
    ]  # fmt: skip
    acts = [{"name": f"servo_{j}", "joint": j, "kind": "position", "kp": 1, "kv": 1,
             "forcerange": [-limit, limit]} for j in ("J1", "J2")]  # fmt: skip
    return {
        "model": {"bodies": bodies, "actuators": acts, "initial": {"J1": 0.0, "J2": 0.0}},
        "links": links,
    }


KEYS = [
    {"t": 0.0, "angles": {"J1": 0.0, "J2": 0.0}},
    {"t": 2.0, "angles": {"J1": 90.0, "J2": 90.0}},
]


def test_gravity_is_lever_times_weight_in_any_direction_of_the_mast() -> None:
    twin = _twin()
    for turned in (0, 30, 90, 200):
        got = plan.gravity(twin["model"], {"J1": turned, "J2": 90})
        assert abs(got["J2"]) == pytest.approx(0.2 * plan.G, rel=1e-9)
        assert got["J1"] == pytest.approx(0, abs=1e-12)
        assert abs(plan.gravity(twin["model"], {"J1": turned, "J2": 30})["J2"]) == pytest.approx(
            0.2 * plan.G * math.sin(math.radians(30))
        )
    assert plan.gravity(twin["model"], {})["J2"] == pytest.approx(0, abs=1e-12)


def test_the_payload_hangs_at_the_end_of_the_last_link() -> None:
    model = plan.loaded(_twin()["model"], 0.5)
    # the box begins 0.0 m above the hinge, the payload hangs 25 mm below that
    assert model["bodies"][-1]["inertial"]["pos"][2] == pytest.approx(0.3 - 0.025)
    got = plan.gravity(model, {"J2": 90})
    assert abs(got["J2"]) == pytest.approx((0.2 - 0.5 * 0.025) * plan.G)
    assert plan.loaded(_twin()["model"], 0) == _twin()["model"]


def test_the_motion_is_eased_as_the_collision_check_and_the_studio_play_it() -> None:
    from vector.forge.designs.check import at_time

    keys = [*KEYS, {"t": 5.0, "angles": {"J1": -30.0}}]
    for t in (-1, 0, 0.3, 1, 2, 3.7, 5, 9):
        assert plan._eased(keys, t) == at_time(keys, t)


def test_the_smallest_gearbox_that_holds_with_half_the_torque() -> None:
    got = plan.size(_twin(), KEYS, 0)
    hold = 0.2 * plan.G
    want = next(r for r in plan.RATIOS if hold <= 0.5 * r * plan.EFFICIENCY * 0.5)
    assert got["ratio"] == want and got["share"] == pytest.approx(
        hold / (0.5 * want * plan.EFFICIENCY), rel=1e-6
    )
    assert got["hold_nm"]["J2"] == pytest.approx(hold)
    # 90 degrees in 2 s, gently: 45 °/s × π/2 at the most
    assert got["slower"] == 1 and got["rpm"] == pytest.approx(45 * math.pi / 2 / 6 * want)


def test_a_motor_that_would_turn_too_fast_makes_the_motion_slower() -> None:
    got = plan.size(_twin(limit=0.09), KEYS, 0)
    assert got["ratio"] == 80 and got["slower"] > 1 and got["rpm"] <= plan.RPM
    assert got["keys"][-1]["t"] == pytest.approx(2 * got["slower"]) == got["seconds"]


def test_a_gearbox_multiplies_torque_and_the_rotor_by_its_square() -> None:
    twin = _twin()
    twin["links"][2]["drive_has_gears"] = True
    got = plan.geared(twin, 50, 0)
    one, two = got["actuators"]
    assert one["forcerange"] == [-20, 20] and two["forcerange"] == [-0.5, 0.5]
    assert got["bodies"][1]["joint"]["armature"] == pytest.approx(1e-5 * 2500)
    assert got["bodies"][2]["joint"]["armature"] == pytest.approx(1e-5)
    assert "armature" not in twin["model"]["bodies"][1]["joint"]  # the file stays as it is


def test_the_plan_has_few_enough_points_and_the_lag_is_the_farthest() -> None:
    model = _twin()["model"]
    points = plan.controls(model, [KEYS[0], {**KEYS[1], "t": 30.0}])
    assert len(points) <= 200 and points[-1]["t"] == 30
    assert points[-1]["values"] == {"servo_J1": 90, "servo_J2": 90}
    series = {"t": [0.0, 2.0], "q:J1": [0.0, 89.0], "q:J2": [2.5, 90.0]}
    assert plan.lag(series, KEYS) == ("J2", 2.5)


def test_a_fast_motor_has_less_to_give() -> None:
    size = {"limit_nm": {"J1": 10.0, "J2": 10.0}, "rpm_per_deg_s": {"J1": 10.0, "J2": 0.0}}
    series = {
        "tau:J1": [4.0, -4.0],
        "qd:J1": [0.0, -60.0],
        "tau:J2": [5.0, 5.0],
        "qd:J2": [0.0, 60.0],
    }
    assert plan.used(series, size) == ("J1", pytest.approx(0.8))  # half its torque at 600 rpm
    assert plan.used({**series, "qd:J1": [0.0, 0.0]}, size) == ("J2", pytest.approx(0.5))


def test_arguments_are_checked_before_anything_runs() -> None:
    assert StudioArgs(params={"upper_arm_length": 260}).payload_kg == 0.5
    for bad in (
        {"params": {"upper_arm_length": 900}}, {"params": {"wings": 2}},
        {"parts": ["warp_core"]}, {"payload_kg": 9}, {"parts": ["rpi4"] * 5},
    ):  # fmt: skip
        with pytest.raises(ValidationError):
            StudioArgs.model_validate(bad)


def test_added_parts_go_to_different_sides_of_the_tower() -> None:
    got = _mounted(["rpi4", "rpi4", "nema17_40", "rpi_pico"])
    assert len({x["key"] for x in got}) == 4
    assert len({x["mate"]["beside"] for x in got}) == 4


def test_a_name_like_a_formula_stays_text_in_the_parts_list() -> None:
    row = {"item": "=1+1", "qty": 1, "what": 'a "b"', "kg": 0.1, "how": "@x"}
    assert '"\'=1+1",1,"a ""b""",0.1,"\'@x"' in plan.csv([row])


def _answers(ctx: Any, monkeypatch: Any, **over: Any) -> list[tuple[str, dict[str, Any]]]:
    """Stand-ins for the solvers; what was asked of them is noted."""
    from types import SimpleNamespace

    from vector.tools import studio

    asked: list[tuple[str, dict[str, Any]]] = []
    twin, files = _twin(), {}
    files["arm6_twin.json"] = twin
    files["arm6.json"] = {"motions": [{"name": "pick_and_place", "keys": KEYS}]}
    size = plan.size(twin, KEYS, 0.5)
    held = size["hold_nm"]
    lines = [0.0, 1.0, 2.0]
    series = {"t": lines, **{f"q:{j}": [plan._eased(KEYS, t)[j] for t in lines] for j in held}}
    tau = over.pop("tau", {})
    series |= {f"tau:{j}": [tau.get(j, 1.0)] * 3 for j in held}
    series |= {f"qd:{j}": [0.0] * 3 for j in held}
    files["result.json"] = {"display": {"series": series}}
    monkeypatch.setattr(studio, "_file", lambda _ctx, _job, name: files[name])
    good = [{"name": "solids", "status": "passed"}]
    counts = {"parts": 3, "joints": 2, "motors": 2, "fasteners": 0}
    bom = [{"item": "arm", "kind": "custom", "id": "a", "qty": 1, "unit_mass_g": 1000,
            "material": "alu"}]  # fmt: skip
    data: dict[str, Any] = {
        "build": {"job": "fj_0123456789abcdef", "counts": counts, "checks": good, "verified": True,
                  "mass_g": 8000, "bom": bom, "mass_basis": "solids", "added": [],
                  "parameters": [{"name": "arm_width", "label": "Arm", "value": 50, "unit": "mm"}]},
        "motion": {"frames": 25, "frames_with_clashes": 0},
        "forge.fea": {"safety_factor_yield": 40, "max_von_mises_away_from_supports_mpa": 5,
                      "max_displacement_mm": 0.01},
        "statics": {"holding_torques": dict(held)},
        "simulate": {"job": "fj_0123456789abcdee", "max_abs_tau": {j: 1.0 for j in held}},
        "forge.render": {"render": {"seconds": 20}, "files": {"png": "arm6_render.png"}},
        **over,
    }  # fmt: skip

    async def submit(tool: str, args: dict[str, Any], **_: Any) -> Any:
        asked.append((tool, args))
        got = data.get(args.get("action") or args.get("analysis") or tool)
        if got is None:
            return SimpleNamespace(id="x", status="failed", result=None,
                                   error={"message": "no such program"})  # fmt: skip
        return SimpleNamespace(id="x", status="completed", error=None,
                               result={"output": {"text": "", "data": got}})  # fmt: skip

    ctx.lab = SimpleNamespace(tools=SimpleNamespace(submit=submit))
    return asked


class _Store:
    def __init__(self) -> None:
        self.kept: dict[str, str] = {}

    def put_text(self, job: str, name: str, text: str) -> dict[str, Any]:
        self.kept[name] = text
        return {"name": name}


def _ctx() -> tuple[Any, _Store]:
    import threading
    from types import SimpleNamespace

    store = _Store()
    forge = SimpleNamespace(runner=SimpleNamespace(artifacts=store))
    return SimpleNamespace(
        lab=None, forge=forge, cancel=threading.Event(), actor="user:owner", execution_id="run"
    ), store


@pytest.mark.anyio
async def test_a_whole_run_meets_its_checks_and_writes_the_report(monkeypatch: Any) -> None:
    from vector.tools.studio import _studio

    ctx, store = _ctx()
    asked = _answers(ctx, monkeypatch)
    out = await _studio(StudioArgs(params={"arm_width": 50}), ctx)
    assert out.verdict == "verified", out.text
    assert [s["key"] for s in out.data["stages"]] == [
        "design", "motion", "strength", "physics", "picture"
    ]  # fmt: skip
    assert "All 8 checks are met" in out.text
    # every tool got the same geometry
    for tool, args in asked:
        if tool != "forge.multibody":
            assert args["params"]["arm_width"] == 50
    assert "# Six-axis arm: studio report" in store.kept["report.md"]
    assert "total,,,1.000," in store.kept["parts.csv"]


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("over", "missed"),
    [
        ({"motion": {"frames": 25, "frames_with_clashes": 2}}, "Positions of the motion"),
        ({"forge.fea": None}, "Safety of the upper arm"),
        ({"statics": {"holding_torques": {"J1": 0.0, "J2": 5.0}}}, "Holding torque"),
        ({"simulate": None}, "Farthest from the plan"),
        ({"tau": {"J2": 99.0}},
         "Largest share of a drive in motion"),
    ],
)  # fmt: skip
async def test_what_fails_is_never_called_met(
    monkeypatch: Any, over: dict[str, Any], missed: str
) -> None:
    from vector.tools.studio import _studio

    ctx, store = _ctx()
    _answers(ctx, monkeypatch, **over)
    out = await _studio(StudioArgs(), ctx)
    assert out.verdict == "not_verified" and missed in out.text
    if None in over.values():  # the step gave no result: not the same as a missed limit
        assert "**not checked**" in store.kept["report.md"]
        assert "Not checked (no result): " in out.text and "Not met" not in out.text
    else:
        assert "**no**" in store.kept["report.md"] and "Not met: " in out.text


@pytest.mark.anyio
async def test_no_picture_is_said_and_costs_no_check(monkeypatch: Any) -> None:
    from vector.tools.studio import _studio

    ctx, _ = _ctx()
    _answers(ctx, monkeypatch, **{"forge.render": None})
    out = await _studio(StudioArgs(), ctx)
    assert out.verdict == "verified" and "Left out: Picture" in out.text


@pytest.mark.anyio
async def test_a_design_that_cannot_be_built_ends_the_run_and_frees_the_place(
    monkeypatch: Any,
) -> None:
    from vector.tools.models import ToolError
    from vector.tools.studio import _studio

    ctx, _ = _ctx()
    _answers(ctx, monkeypatch, build=None)
    for _i in range(2):  # the second one is not "busy"
        with pytest.raises(ToolError, match="could not be built"):
            await _studio(StudioArgs(), ctx)
    with pytest.raises(ToolError, match="widest base plate"):
        await _studio(StudioArgs(params={"plate_size": 230}, parts=["rpi4"]), ctx)
    _answers(ctx, monkeypatch)
    assert (await _studio(StudioArgs(), ctx)).verdict == "verified"


def test_the_answer_is_also_said_in_arabic() -> None:
    data = {"mass_kg": 9.83, "seconds": 200.4, "ok": True, "checks": [1] * 9}
    got = _arabic(data, 0.5, 0, [])
    assert "9.8" in got and "200" in got and "وعددها 9" in got and "لم يُصنع شيء" in got
    assert "2 من 9" in _arabic({**data, "ok": False}, 0.5, 2, ["Picture"])
