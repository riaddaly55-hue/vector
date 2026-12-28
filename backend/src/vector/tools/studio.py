"""``machine.studio``: one request takes the studio's detailed six-axis arm through the whole chain
(Directive #5 item H): CAD with library parts, collisions along its motion, strength, gearboxes and
physics, a photoreal picture, parts list and report. Every step is a tool call of its own, decided
by Guardian and recorded like any other. Docs: docs/machine.md."""

from __future__ import annotations

import asyncio
import json
import re
import time
from datetime import UTC, datetime
from typing import Annotated, Any

from pydantic import Field, StringConstraints, field_validator

from vector.machine import report
from vector.machine import studio as plan
from vector.tools.base import Args, Tool, ToolContext, define
from vector.tools.forge import ForgeOut
from vector.tools.machine import _ONE, CAP, NOTE, _Run, _together
from vector.tools.models import Limits, ToolError
from vector.tools.sensing import Num, _f, _health, _sources

TID = "machine.studio"
PLATE = 260.0  # mm, the widest base plate: room for added parts beside the tower
SIDES = ("+x", "+y", "-x", "-y")  # of the tower, one for each added part
SAFETY = 2.0
LAG = 3.0  # degrees
BUDGET = 285.0  # seconds; a tool may take 300
OPEN = [
    "Nothing was built or measured.",
    "The gearboxes are not in the drawing: the motors are drawn alone. Ratio, efficiency (0.8), "
    "and stiffness are assumptions; play and wear are not in the calculation.",
    "The housings are drawn solid, so the arm is heavier here than a hollow one.",
    "Only the upper arm was calculated with finite elements; bolts, bearings and the other links "
    "were not.",
    "The gearbox is chosen for this pick and place. Stretched out farther than on its way, the arm "
    "can need more than half of a drive to hold still.",
    "The motors are taken to keep half of their holding torque up to 600 turns a minute, which is "
    "typical; the data sheet of motor and driver decides.",
    "The simulation knows no contacts: the cup holds the payload from start to end. The payload "
    "itself is not in the collision check.",
    "No device that notices people is part of the design.",
]
Name = Annotated[str, StringConstraints(max_length=40)]


class StudioArgs(Args):
    """The detailed six-axis desktop arm through design, strength, motion, physics and picture."""

    params: dict[Name, float] = Field(
        default_factory=dict, max_length=16, description="sizes of forge.design arm6, mm"
    )
    parts: list[Name] = Field(
        default_factory=list, max_length=4,
        description="ids of library parts to mount on the base plate",
    )  # fmt: skip
    payload_kg: Num = _f(0, 3, 0.5, "at the cup")
    picture: bool = Field(default=True, description="render a photoreal picture (Blender Cycles)")

    @field_validator("params")
    @classmethod
    def _sizes(cls, v: dict[str, float]) -> dict[str, float]:
        from vector.forge.designs import arm6, bounded

        bounded(v, arm6.PARAMS)
        return v

    @field_validator("parts")
    @classmethod
    def _known(cls, v: list[str]) -> list[str]:
        from vector.forge.library import CATALOGUE

        for x in v:
            if x not in CATALOGUE:
                raise ValueError(f"no library component {x!r}")
        return v


ARGS: dict[str, type[Args]] = {"studio": StudioArgs}


def _mounted(parts: list[str]) -> list[dict[str, Any]]:
    """The parts on top of the base plate, each on its own side of the tower."""
    return [
        {
            "key": f"{re.sub('[^a-z0-9_]', '_', p)[:20]}_{i + 1}", "component": p,
            "mate": {"host": "base_plate", "normal": (0, 0, 1), "centre": (0, 0, 8),
                     "beside": SIDES[i]},
        }
        for i, p in enumerate(parts)
    ]  # fmt: skip


def _file(ctx: ToolContext, job: str, name: str) -> dict[str, Any]:
    path = ctx.forge.runner.artifacts.path(job, name)
    if path is None:
        raise ToolError("not_found", f"{name} of the design is missing")
    got: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return got


async def _build(run: _Run, a: StudioArgs, params: dict[str, float]) -> dict[str, Any]:
    s = run.stage("design", "Design")
    added = _mounted(a.parts)
    args = {"action": "build", "design": "arm6", "params": params, "added": added, "step": True}
    got = await run.call(s, "forge.design", args)
    if not got or not got.get("job"):
        why = s["calls"][-1].get("why") or s["calls"][-1].get("text") or "no result"
        raise ToolError("cad_failed", f"the arm could not be built: {why}")
    count = got["counts"]
    good = [c for c in got["checks"] if c["status"] == "passed"]
    run.check("model", "Checks of the CAD model", got["verified"], len(good), len(got["checks"]),
              "", "every solid valid; parts, motors, screws and joints counted")  # fmt: skip
    for x in got.get("added") or []:
        hits = x.get("overlaps") or []
        over = x.get("over_edge_mm") or 0.0
        run.check(f"part_{x['key']}", f"{x['name']} sits free on the plate",
                  x["status"] == "mated" and not hits and over <= 0,
                  over if over > 0 else float(len(hits)), 0,
                  "mm over the edge" if over > 0 else "overlaps",
                  "cut with every other solid; stands within the edges of the plate")  # fmt: skip
    s["text"] = (
        f"{count['parts']} solids, {count['joints']} joints, {count['motors']} motors and "
        f"{count['fasteners']} fasteners from the library, {got['mass_g'] / 1000:.2f} kg."
        + (f" On the base plate: {', '.join(x['name'] for x in got['added'])}." if added else "")
    )
    return got


async def _collisions(run: _Run, s: dict[str, Any], params: dict[str, float], parts: Any) -> None:
    args = {"action": "motion", "design": "arm6", "params": params, "added": parts}
    got = await run.call(s, "forge.design", args)
    n = got.get("frames_with_clashes") if got else None
    run.check("collisions", "Positions of the motion with a collision", n == 0,
              n, 0, f"of {got['frames']}" if n is not None and got else "",
              "exact cuts of the solids")  # fmt: skip
    s["text"] = (
        f"Pick and place: {got['frames']} positions, {'no' if n == 0 else n} collision"
        f"{'' if n in (0, 1) else 's'}." if n is not None and got else "Not checked."
    )  # fmt: skip


async def _strength(run: _Run, s: dict[str, Any], a: StudioArgs, params: dict[str, float]) -> None:
    from vector.forge.fea_spec import ARM_LINK_GEOMETRY

    size = {k: v for k, v in params.items() if k in ARM_LINK_GEOMETRY}
    got = await run.call(
        s, "forge.fea",
        {"template": "arm6_upper_arm", "params": {**size, "payload_kg": a.payload_kg}},
    )  # fmt: skip
    safe = got.get("safety_factor_yield") if got else None
    moment = ((got or {}).get("load_basis") or {}).get("j2_moment_nm")
    run.check("yield", "Safety of the upper arm against yield", safe is not None and safe >= SAFETY,
              safe, SAFETY, "", "finite elements, twice the weight, an upper "
              "bound beyond any pose the arm can reach"
              + (f": {moment:.3g} N·m at J2" if moment else ""))  # fmt: skip
    rows = ((got or {}).get("convergence") or {}).get("rows") or []
    most = max((v for r in rows if "Mises" in r["quantity"] for v in r["values"]),
               default=(got or {}).get("max_von_mises_away_from_supports_mpa"))  # fmt: skip
    s["text"] = (
        f"Upper arm of aluminium: {most:.2g} MPa at most on three meshes, "
        f"{got['max_displacement_mm'] * 1000:.2g} µm of sag, "
        f"{safe:.0f} times safe against yield." if got and safe else "Not calculated."
    )  # fmt: skip


async def _physics(
    run: _Run, s: dict[str, Any], size: dict[str, Any], model: dict[str, Any]
) -> None:
    joint = max(size["hold_nm"], key=lambda n: size["hold_nm"][n])
    pose = size["worst"][joint]
    held = {**model, "initial": {n: pose.get(n, 0.0) for n in model["initial"]}}
    still = await run.call(
        s, "forge.multibody", {"kind": "model", "analysis": "statics", "model": held}
    )
    if still:
        got, hand = abs(still["holding_torques"][joint]), size["hold_nm"][joint]
        off = 100 * (got / hand - 1)
        s["hold"] = {"joint": joint, "solver": got, "hand": hand}
        run.check("hold", "Holding torque, solver against lever sum", abs(off) <= 1, off, 1, "%",
                  "MuJoCo against weight × lever; both use the masses of the solids")  # fmt: skip
    run.check("share", "Largest share of a drive to hold the arm", size["share"] <= plan.SHARE,
              100 * size["share"], 100 * plan.SHARE, "%",
              f"with gearboxes of {size['ratio']:g}:1, everywhere on the way")  # fmt: skip
    run.check("rpm", "Fastest motor", size["rpm"] <= plan.RPM + 1e-6, size["rpm"], plan.RPM,
              "rpm", "from the plan of the motion")  # fmt: skip
    sim = await run.call(
        s, "forge.multibody",
        {"kind": "model", "analysis": "simulate", "model": model,
         "simulation": {"duration_s": size["seconds"] + 0.5, "sample_hz": 50,
                        "controls": plan.controls(model, size["keys"])}},
    )  # fmt: skip
    if not sim:
        run.check("follow", "Farthest from the plan", False, None, LAG, "°", "no result")
        s["text"] = "Not simulated."
        return
    full = await asyncio.to_thread(_file, run.ctx, sim["job"], "result.json")
    series = full["display"]["series"]
    most, top = await asyncio.to_thread(plan.used, series, size)
    run.check("peak", "Largest share of a drive in motion", 0 < top < 0.97, 100 * top, 97, "%",
              f"joint {most}, MuJoCo with the payload all the way; share of the torque the motor "
              "is taken to have left at its speed")  # fmt: skip
    who, far = await asyncio.to_thread(plan.lag, series, size["keys"])
    run.check("follow", "Farthest from the plan", far <= LAG, far, LAG, "°",
              f"joint {who}, position servos behind the gearboxes")  # fmt: skip
    s.update(torques=sim["max_abs_tau"], limits=size["limit_nm"])
    s["text"] = (
        f"Pick and place in {size['seconds']:.1f} s with gearboxes of {size['ratio']:g}:1: at most "
        f"{100 * top:.0f} % of what a drive can give ({most}), "
        f"{far:.1f}° from the plan at most."
    )


async def _picture(run: _Run, s: dict[str, Any], params: dict[str, float], parts: Any) -> None:
    got = await run.call(
        s, "forge.render",
        {"design": "arm6", "params": params, "added": parts, "width": 1280, "height": 720,
         "samples": 48, "azimuth": 40.0, "elevation": 14.0},
        optional=True,
    )  # fmt: skip
    if got and got.get("render"):
        s["file"] = got["files"]["png"] if isinstance(got["files"]["png"], str) else None
        s["text"] = f"Blender Cycles, 1280 × 720, {got['render']['seconds']:.0f} s."
    else:
        s["status"] = "skipped"
        s["text"] = f"No picture: {s['calls'][-1].get('why') or 'the renderer gave none'}."


async def _in_time(run: _Run, s: dict[str, Any], work: Any, left: float) -> None:
    """The picture may take long on a slow computer: the rest does not wait for it for ever."""
    try:
        await asyncio.wait_for(work, max(1.0, left))
    except TimeoutError:
        s["status"], s["text"] = "skipped", "No picture: it was not ready in time."


def _arabic(data: dict[str, Any], payload: float, missed: int, skipped: list[str]) -> str:
    n = len(data["checks"])
    return (
        f"ذراع سداسية المحاور وزنها {data['mass_kg']:.1f} كغ لحمولة {payload:g} كغ، صُممت وفُحصت في "
        f"{data['seconds']:.0f} ثانية. "
        + (f"تحققت كل الفحوص وعددها {n}. " if data["ok"]
           else f"لم يتحقق من الفحوص {missed} من {n}. " if missed
           else "لم تكتمل إحدى الخطوات. ")
        + (f"خطوات تُركت: {len(skipped)}. " if skipped else "")
        + "نتائج محسوبة ومحاكاة، لم يُصنع شيء ولم يُقس."
    )  # fmt: skip


async def _studio(a: StudioArgs, ctx: ToolContext) -> ForgeOut:
    if ctx.lab is None or ctx.lab.tools is None or ctx.forge is None:
        raise ToolError("unavailable", "the design chain is not configured", status=503)
    if not _ONE.acquire(blocking=False):
        raise ToolError("busy", "another arm is being designed; try again in a few minutes")
    t0 = time.monotonic()
    run = _Run(ctx)
    params = dict(a.params)
    if a.parts:
        params.setdefault("plate_size", PLATE)
        if params["plate_size"] < PLATE:
            _ONE.release()
            raise ToolError("invalid_params", "added parts need the widest base plate, 260 mm")
    try:
        got = await _build(run, a, params)
        twin = await asyncio.to_thread(_file, ctx, got["job"], "arm6_twin.json")
        side = await asyncio.to_thread(_file, ctx, got["job"], "arm6.json")
        size = await asyncio.to_thread(plan.size, twin, side["motions"][0]["keys"], a.payload_kg)
        model = plan.geared(twin, size["ratio"], a.payload_kg)
        stages = {
            k: run.stage(k, t) for k, t in (
                ("motion", "Motion"), ("strength", "Strength"), ("physics", "Physics"),
                *([("picture", "Picture")] if a.picture else []),
            )
        }  # fmt: skip
        parts = _mounted(a.parts)
        jobs = [
            _strength(run, stages["strength"], a, params),
            _physics(run, stages["physics"], size, model),
            _collisions(run, stages["motion"], params, parts),
        ]
        if a.picture:
            jobs.append(
                _in_time(run, stages["picture"], _picture(run, stages["picture"], params, parts),
                         BUDGET - (time.monotonic() - t0))
            )  # fmt: skip
        await _together(*jobs)
    finally:
        _ONE.release()
    order = ["model", *[c["key"] for c in run.checks if c["key"].startswith("part_")],
             "collisions", "yield", "hold", "share", "rpm", "peak", "follow"]  # fmt: skip
    run.checks.sort(key=lambda c: order.index(c["key"]))
    rows = plan.parts(got["bom"])
    ok = all(c["ok"] for c in run.checks) and all(s["status"] != "failed" for s in run.stages)
    data: dict[str, Any] = {
        "kind": "studio",
        "need": {"payload_kg": a.payload_kg},
        "sizes": {
            p["label"]: f"{p['value']:g} {p['unit']}".strip()
            for p in got["parameters"] if p["name"] != "finish"
        },
        "added": [x["name"] for x in got.get("added") or []],
        "drive": {"ratio": size["ratio"], "efficiency": plan.EFFICIENCY, "hertz": plan.HERTZ,
                  "slower": size["slower"], "seconds": size["seconds"]},
        "stages": run.stages, "checks": run.checks, "bom": rows, "basis": got["mass_basis"],
        "mass_kg": got["mass_g"] / 1000, "ok": ok, "open": OPEN, "job": got["job"],
        "seconds": time.monotonic() - t0,
    }  # fmt: skip
    store = ctx.forge.runner.artifacts
    files = [
        store.put_text(got["job"], "report.md",
                       report.studio(data, datetime.now(UTC).date().isoformat())),
        store.put_text(got["job"], "parts.csv", plan.csv(rows)),
    ]  # fmt: skip
    missed = [c["what"] for c in run.checks if not c["ok"] and c["value"] is not None]
    unseen = [c["what"] for c in run.checks if not c["ok"] and c["value"] is None]
    skipped = [s["title"] for s in run.stages if s["status"] == "skipped"]
    data["text_ar"] = _arabic(data, a.payload_kg, len(missed) + len(unseen), skipped)
    return ForgeOut(
        tool=TID,
        verdict="verified" if ok else "not_verified",
        data=data,
        artifacts=[f for f in files if f],
        text=(
            f"Six-axis arm, {data['mass_kg']:.1f} kg, for {a.payload_kg:g} kg, designed and "
            f"checked in {data['seconds']:.0f} s. "
            + (f"All {len(run.checks)} checks are met. " if ok
               else f"Not met: {', '.join(missed)}. " if missed
               else "" if unseen else "A stage failed. ")
            + (f"Not checked (no result): {', '.join(unseen)}. " if unseen else "")
            + (f"Left out: {', '.join(skipped)}. " if skipped else "")
            + NOTE
        ),
    )  # fmt: skip


def _scope(_a: Any, _ctx: ToolContext) -> list[tuple[str, str | None]]:
    return [(CAP, None)]


def studio_tools() -> list[Tool]:
    return [
        Tool(
            define(
                id=TID,
                name="Studio run",
                category="engineering",
                description="Take the detailed six-axis desktop arm through everything in one go: "
                "CAD with library parts, collisions along its pick and place, finite elements of "
                "the upper arm, gearboxes, MuJoCo physics, a photoreal picture, parts list and "
                "report. For one step alone use forge.design, forge.fea or forge.render.",
                input_model=StudioArgs,
                output_model=ForgeOut,
                capabilities=(CAP,),
                risk=1,
                side_effect="compute",
                status="implemented",
                timeout_s=300.0,
                version="0.3.2",
                limits=Limits(max_output_bytes=2_000_000),
                documentation="Every step is a tool call of its own, decided by Guardian. "
                "Methods, checks and limits in docs/machine.md.",
            ),
            StudioArgs,
            ForgeOut,
            _studio,
            _scope,
            _sources,
            _health,
        )
    ]
