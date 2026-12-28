"""``machine.arm``: one request designs a small robot arm from reach and payload (Directive #4,
final integration test). It runs the other tools one after the other (sources, material, drives,
sizing by finite elements, CAD, motion, control, battery, heat, failures, drawings, costs), each
of them decided by Guardian and recorded like any other call, compares their results with hand
formulas, and writes a report and a parts list. Docs: docs/machine.md."""

from __future__ import annotations

import asyncio
import math
import threading
from datetime import UTC, datetime
from typing import Any

from pydantic import Field

from vector.machine import arm, report
from vector.tools.base import Args, Tool, ToolContext, define
from vector.tools.forge import ForgeOut
from vector.tools.models import Limits, ToolError
from vector.tools.sensing import Num, _f, _health, _sources

CAP = "machine.run"
TID = "machine.arm"
SEARCH = "web.search_scholarly"
PATIENCE = 20.0  # seconds to wait for the owner once the design is ready
NOTE = "Calculated and simulated, not built or measured."


class ArmArgs(Args):
    """A small robot arm with three driven axes: turn, shoulder, elbow."""

    reach_mm: Num = _f(300, 900, 450.0, "shoulder axis to the flange with the arm straight")
    upper_mm: Num | None = _f(100, 640, None, "shoulder to elbow, 35-70 % of the reach; else 55 %")
    payload_kg: Num = _f(0.1, 5, 1.0, "gripper included")
    move_s: Num = _f(0.4, 5, 1.0, "time for a quarter turn of an axis")
    hours: Num = _f(0.1, 24, 2.0, "running time on the battery")
    sag_mm: Num | None = _f(0.1, 20, None, "elastic sag allowed at the flange; else reach/500")
    safety: Num = _f(1.2, 10, 2.0, "against yield")
    person_m: Num = _f(1.4, 2.1, 1.75, "body height of the person beside it")
    literature: bool = Field(
        default=False,
        description="also search OpenAlex for literature (one fixed search; Guardian decides)",
    )


#: one design at a time, so that the second place for tools stays free
_ONE = threading.Lock()


class _Run:
    """The course of one design: every stage with what was called, found and checked."""

    def __init__(self, ctx: ToolContext) -> None:
        self.ctx = ctx
        self.stages: list[dict[str, Any]] = []
        self.checks: list[dict[str, Any]] = []
        self.finished = False
        self.gate = asyncio.Semaphore(2)  # solver processes at a time

    def stage(self, key: str, title: str) -> dict[str, Any]:
        s: dict[str, Any] = {"key": key, "title": title, "status": "done", "text": "", "calls": []}
        self.stages.append(s)
        return s

    async def call(
        self, s: dict[str, Any], tool: str, args: dict[str, Any], optional: bool = False
    ) -> dict[str, Any] | None:
        """Result data of a tool, or None if it could not run; the reason is kept."""
        async with self.gate:
            if self.ctx.cancel.is_set():
                raise ToolError("cancelled", "the design was stopped")
            tools = self.ctx.lab.tools
            try:
                rec = await tools.submit(
                    tool, args, actor=self.ctx.actor,
                    origin={"machine": self.ctx.execution_id}, within=self.ctx.execution_id,
                )  # fmt: skip
            except ToolError as exc:
                s["calls"].append({"tool": tool, "status": "refused", "why": exc.message})
                s["status"] = "skipped" if optional else "failed"
                return None
        if rec.status == "awaiting_approval":  # the design goes on without it
            tools.withdraw(rec.id, "the design went on without it")
        call: dict[str, Any] = {"tool": tool, "id": rec.id, "status": rec.status}
        s["calls"].append(call)
        if rec.status != "completed" or not rec.result:
            call["why"] = (rec.error or {}).get("message") or rec.status.replace("_", " ")
            s["status"] = "skipped" if optional else "failed"
            return None
        out = rec.result["output"]
        call["text"] = str(out.get("text", ""))[:600]
        data: dict[str, Any] = out.get("data") or {}
        if data.get("job"):
            call["job"] = data["job"]
        if out.get("verdict") == "failed" and data.get("error"):  # a solver that gave no result
            call["verdict"], call["why"] = "failed", str(data["error"].get("message", ""))[:300]
            s["status"] = "skipped" if optional else "failed"
            return None
        if out.get("verdict") in ("failed", "not_verified"):
            call["verdict"] = out["verdict"]
            s["status"] = "failed"
        return data

    def check(
        self,
        key: str,
        what: str,
        ok: bool,
        value: float | None,
        limit: float | None,
        unit: str,
        how: str,
    ) -> None:
        self.checks.append(
            {
                "key": key,
                "what": what,
                "ok": bool(ok),
                "value": value,
                "limit": limit,
                "unit": unit,
                "how": how,
            }
        )


async def _together(*jobs: Any) -> list[Any]:
    """All of them; if one breaks, the others are stopped before anything else happens."""
    tasks = [asyncio.ensure_future(j) for j in jobs]
    try:
        return list(await asyncio.gather(*tasks))
    finally:
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def _literature(run: _Run, s: dict[str, Any]) -> None:
    """A search in OpenAlex beside the design. The question waits for the owner until the design
    is finished and a little longer; then it is taken back."""
    tools = run.ctx.lab.tools
    try:
        rec = await tools.submit(
            "web.search_scholarly",
            {"query": "lightweight robot arm design actuator sizing", "provider": "openalex",
             "max_results": 5},
            actor=run.ctx.actor, origin={"machine": run.ctx.execution_id},
            within=run.ctx.execution_id,
        )  # fmt: skip
    except ToolError as exc:
        s["calls"].append({"tool": SEARCH, "status": "refused", "why": exc.message})
        s["status"], s["text"] = "skipped", f"No literature search: {exc.message}."
        return
    late = math.inf
    try:
        while rec.status in ("awaiting_approval", "proposed", "running"):
            now = asyncio.get_running_loop().time()
            if run.finished:
                late = min(late, now + PATIENCE)
            if now > late or run.ctx.cancel.is_set():
                break
            await asyncio.sleep(0.5)
            rec = tools.get_record(rec.id)
    finally:
        if tools.get_record(rec.id).status == "awaiting_approval":
            tools.withdraw(rec.id, "the design was finished without it")
    call: dict[str, Any] = {"tool": SEARCH, "id": rec.id, "status": rec.status}
    s["calls"].append(call)
    if rec.status == "completed" and rec.result:
        found = rec.result["output"].get("results", [])
        s["literature"] = [{k: w.get(k) for k in ("title", "url", "published")} for w in found]
        s["text"] = f"{len(found)} titles from OpenAlex, for reading: nothing was taken from them."
        return
    call["why"] = (rec.error or {}).get("message") or (
        "nobody allowed the search in time"
        if rec.status == "awaiting_approval" else rec.status.replace("_", " ")
    )  # fmt: skip
    s["status"], s["text"] = "skipped", f"No literature search: {call['why']}."


async def _sources_stage(run: _Run) -> dict[str, Any]:
    s = run.stage("sources", "Sources")
    found: dict[str, Any] | None
    s["found"] = []
    for word in ("beam", "motor", "robot"):
        found = await run.call(s, "lab.records", {"sources": True, "find": word}, optional=True)
        s["found"] += [x for x in (found or {}).get("sources", [])[:3] if x not in s["found"]]
    s["text"] = "Own source library only; no literature search was asked for."
    return s


async def _material(run: _Run) -> arm.Metal:
    s = run.stage("material", "Material")
    pick = await run.call(
        s, "forge.materials",
        {"action": "select", "index": "stiff_light_beam", "categories": ["metal"], "limit": 12,
         "minimum": {"yield_strength_mpa": 150, "elongation_pct": 8, "fatigue_strength_mpa": 80},
         "maximum": {"cost_usd_kg": 15}},
    )  # fmt: skip
    if not pick or not pick["ranked"]:
        raise ToolError("no_material", "no metal of the database meets the needs")
    ranked = pick["ranked"]
    near = [m for m in ranked if m["index"] >= 0.75 * ranked[0]["index"]]
    full = []
    for m in near[:5]:
        got = await run.call(s, "forge.materials", {"action": "get", "material": m["id"]})
        if got:
            full.append(got["material"])
    if not full:
        raise ToolError("no_material", "the material data could not be read")
    m = min(full, key=lambda x: (x["cost_usd_kg"], -x["yield_strength_mpa"]))
    s["ranked"] = [{"name": x["name"], "index": x["index"]} for x in ranked[:8]]
    s["choice"] = m
    s["text"] = (
        f"{m['name']}: the cheapest of {len(full)} metals within 25 % of the best stiffness for "
        f"its weight ({ranked[0]['name']})."
    )
    return arm.Metal(
        m["id"], m["name"], m["youngs_modulus_gpa"] * 1e3, m["density_kg_m3"],
        m["yield_strength_mpa"], m.get("fatigue_strength_mpa"), m["cost_usd_kg"],
    )  # fmt: skip


async def _section(run: _Run, d: arm.Design) -> None:
    """Height of the bar by finite elements, then both links with holes and slots."""
    s = run.stage("sizing", "Sizing by finite elements")
    p = arm.tip_load(d)
    allowed = d.need.sag_mm - arm.column(d)["sag_mm"]
    guess = d.height_mm
    got = None
    if guess > 16:  # else the smallest bar made is stiff enough: nothing to search
        got = await run.call(
            s, "forge.optimize",
            {"kind": "fea_sizing", "sizing": {
                "params": {"length": d.need.reach_mm, "width": d.thick_mm, "load_n": p},
                "material": d.metal.id, "limit": allowed, "lower": max(5.0, guess * 0.75),
                "upper": guess * 1.3, "tolerance_pct": 2.0}},
        )  # fmt: skip
    if got and got.get("objective"):
        d.height_mm = max(16.0, arm.even(got["objective"]["value"]))
        s["runs"] = got["runs"]
    fea = await _whole(run, s, d)
    for _ in range(2):
        if not fea or fea["max_displacement_mm"] <= d.need.sag_mm - arm.column(d)["sag_mm"]:
            break
        d.height_mm += 2.0
        fea = await _whole(run, s, d)
    p, hand = arm.tip_load(d), arm.beam(d, arm.tip_load(d))
    add = arm.column(d)["sag_mm"]
    s.update(load_n=p, height_mm=d.height_mm, thick_mm=d.thick_mm, hand=hand, column=arm.column(d))
    if not fea:
        s["text"] = "The finite-element run failed; the size comes from the beam formula alone."
        run.check("sag", "Sag at the flange", False, None, d.need.sag_mm, "mm", "no solver result")
        return
    sag, mpa = fea["max_displacement_mm"], fea["max_von_mises_away_from_supports_mpa"]
    s.update(sag_mm=sag, mpa=mpa)
    s["text"] = (
        f"Bar {d.height_mm:g} × {d.thick_mm:g} mm. Stretched out: {sag + add:.2f} mm of sag "
        f"({add:.2f} of it from the column), {mpa:.0f} MPa."
    )
    run.check("sag", "Sag at the flange",
              sag + add <= d.need.sag_mm, sag + add, d.need.sag_mm, "mm",
              "finite elements of both links, column by formula")  # fmt: skip
    more = arm.swing(d)
    s["swing"] = more
    safe = d.metal.yield_mpa / (mpa * more)
    run.check("yield", "Safety against yield", safe >= d.need.safety, safe, d.need.safety, "",
              f"finite elements away from the clamp, times {more:.2f} for speeding up")  # fmt: skip
    if d.metal.fatigue_mpa:
        safe = d.metal.fatigue_mpa / (mpa * more / 2)
        run.check("fatigue", "Safety against fatigue", safe >= 1.5, safe, 1.5, "",
                  "full torque on and off, always bent to the same side: amplitude is half the "
                  "stress; polished sample")  # fmt: skip
    off = sag / hand["sag_mm"] - 1
    run.check("beam", "Solver against beam formula", abs(off) <= 0.15, 100 * off, 15, "%",
              "the formula knows no holes and slots")  # fmt: skip


async def _whole(run: _Run, s: dict[str, Any], d: arm.Design) -> dict[str, Any] | None:
    return await run.call(s, "forge.fea", arm.stretched(d, arm.tip_load(d)))


async def _cad(run: _Run, d: arm.Design) -> dict[str, Any]:
    s = run.stage("cad", "Assembly")
    got = await run.call(s, "forge.cad_assembly", {"assembly": arm.assembly(d)})
    if not got:
        why = s["calls"][-1].get("why") or "no result"
        raise ToolError("cad_failed", f"the assembly could not be built: {why}")
    hits = [o for p in got["interference"] for o in p["overlaps"]]
    kg = got["mass_properties"]["mass_kg"] - d.need.payload_kg
    s.update(mass_kg=kg, poses=len(got["interference"]))
    s["text"] = (
        f"{len(got['parts'])} parts, {kg:.2f} kg without the payload, "
        + (f"{len(hits)} collisions" if hits else "no collision")
        + f" in {len(got['interference'])} positions."
    )
    run.check("touch", "Parts that touch each other", not hits, len(hits), 0, "",
              f"exact solids in {len(got['interference'])} positions; not in between")  # fmt: skip
    parts: dict[str, Any] = got["parts"]
    return parts


async def _drives(run: _Run, d: arm.Design, cad: dict[str, Any]) -> dict[str, Any]:
    """The chosen drives with the masses of the finished solids."""
    s = run.stage("drives", "Drives")
    d.loads = arm.loads(d, arm.weighed(d, cad))
    out: dict[str, Any] = {}
    words = []
    for name in ("yaw", "shoulder", "elbow"):
        for attempt in range(2):
            v: arm.Drive = getattr(d, name)
            m, w = v.motor, d.loads[name]
            got = await run.call(
                s, "actuator.servo",
                {"motor": {
                    "voltage_v": m.voltage_v, "resistance_ohm": m.resistance_ohm,
                    "kt_nm_a": m.kt_nm_a, "no_load_a": m.no_load_a,
                    "r_housing_ambient": m.r_housing_ambient,
                    "r_winding_housing": m.r_winding_housing, "inertia_kg_m2": m.inertia_kg_m2},
                 "ratio": d.ratios[name], "efficiency": arm.EFFICIENCY,
                 "load_inertia_kg_m2": w["inertia"], "gravity_nm": w["hold_nm"],
                 "angle_deg": 90.0, "time_s": d.need.move_s, "dwell_s": d.need.move_s / 2},
            )  # fmt: skip
            if not got or got["size"]["ok"] or attempt:
                break
            drive, d.ratios[name] = arm.choose(w, d.need.move_s, v.peak_nm * 0.99)
            if drive != v:
                break  # a larger drive changes the solids: the check says it
        if not got:
            run.check(
                f"drive_{name}", f"Drive of the {name}", False, None, arm.MARGIN, "×", "no result"
            )
            continue
        size = got["size"]
        peak = arm.output_peak(w, d.need.move_s)
        margin = size["current_margin"] or 0.0
        copper = size["rms_current_a"] ** 2 * size["hot_resistance_ohm"]
        out[name] = {
            "drive": v.name, "ratio": d.ratios[name], "hold_nm": w["hold_nm"], "peak_nm": peak,
            "limit_nm": v.peak_nm, "inertia": w["inertia"], "margin": margin,
            "rms_a": size["rms_current_a"], "peak_a": size["peak_current_a"],
            "volts": size["voltage_needed_v"], "winding_c": size["winding_c"],
            "ohm": size["hot_resistance_ohm"], "joule": size["energy_per_cycle_j"],
            "error_deg": got["simulation"]["max_error_deg"],
            "loss": arm.warmth(v, w, d.ratios[name], d.need.move_s, copper),
        }  # fmt: skip
        words.append(f"{name}: {v.name}, {d.ratios[name]:g}:1, holds {w['hold_nm']:.2g} N·m")
        run.check(f"drive_{name}", f"Drive of the {name}",
                  size["ok"] and margin >= arm.MARGIN and peak <= v.peak_nm,
                  margin, arm.MARGIN, "×", "current that may flow all the time over the current "
                  "needed, always in the worst position")  # fmt: skip
    s["axes"] = out
    s["text"] = "; ".join(words) + "."
    return out


async def _motion(run: _Run, d: arm.Design, axes: dict[str, Any]) -> None:
    s = run.stage("motion", "Motion")
    spec = arm.assembly(d)
    still = await run.call(
        s, "forge.multibody",
        {"kind": "assembly", "analysis": "statics",
         "assembly": {"spec": spec, "pose": {"upper_arm": 90.0, "forearm": 0.0}}},
    )  # fmt: skip
    if still:
        got = abs(still["holding_torques"]["upper_arm"])
        hand = d.loads["shoulder"]["hold_nm"]
        off = 100 * (got / hand - 1)
        s["hold"] = {"solver": got, "hand": hand}
        run.check("hold", "Holding torque, solver against lever sum", abs(off) <= 1, off, 1, "%",
                  "MuJoCo against mass × distance; the masses of the solids are used in both, so "
                  "this checks the geometry, not the masses")  # fmt: skip
    plan = arm.pick_and_place(d)
    inertia = d.loads["shoulder"]["inertia"]
    stiff = min(1e5, inertia * (2 * math.pi * 8) ** 2)  # position loops of 8 Hz, as in the sizing
    start = {j: plan["stops"][0][j] for j in ("turret", "upper_arm", "forearm")}
    sim = await run.call(
        s, "forge.multibody",
        {"kind": "assembly", "analysis": "simulate",
         "assembly": {"spec": spec, "pose": start, "kp": stiff,
                      "kv": min(1e4, 2 * math.sqrt(stiff * inertia))},
         "simulation": {"duration_s": min(60.0, plan["seconds"] + 0.3), "controls": plan["keys"]}},
    )  # fmt: skip
    s.update(stops=plan["stops"], seconds=plan["seconds"], lowest_mm=plan["lowest_mm"])
    run.check("table", "Payload above the table", plan["lowest_mm"] >= d.need.cube_mm / 2,
              plan["lowest_mm"] - d.need.cube_mm / 2, 0, "mm",
              "lowest point of the planned way, tilting of the payload left out")  # fmt: skip
    if not sim:
        run.check("cycle", "Torques of the pick and place", False, None, None, "N·m", "no result")
        return
    s["torques"] = sim["max_abs_tau"]
    names = {"turret": "yaw", "upper_arm": "shoulder", "forearm": "elbow"}
    for joint, name in names.items():
        limit = getattr(d, name).peak_nm
        run.check(f"peak_{name}", f"Peak torque of the {name} in the cycle",
                  sim["max_abs_tau"][joint] <= limit,
                  sim["max_abs_tau"][joint], limit, "N·m", "MuJoCo simulation")  # fmt: skip
        if name in axes:
            axes[name]["cycle_nm"] = sim["max_abs_tau"][joint]
    s["text"] = (
        f"Pick and place in {plan['seconds']:.1f} s with {d.need.payload_kg:g} kg: largest torque "
        f"{sim['max_abs_tau']['upper_arm']:.3g} N·m at the shoulder."
        + (f" The part lies on a stand of {plan['stand_mm']:.0f} mm." if plan["stand_mm"] else "")
    )


async def _electrics(run: _Run, d: arm.Design, axes: dict[str, Any]) -> dict[str, Any] | None:
    n = d.need
    s = run.stage("control", "Controller")
    v = d.shoulder
    least, most = arm.inertias(d)
    whole = math.sqrt(least * most)  # the controller is tuned for the middle of both
    loop = await run.call(
        s,
        "system.control",
        {"plant": "axis", "inertia": whole, "friction": 0.05 * v.peak_nm, "crossover_hz": 3.0},
    )
    if loop:
        s.update(gains=loop["gains"], margins=loop["margins"], code=loop.get("code"))
        wide = most / whole <= 2.0
        ok = wide and loop["stable"] and all(x["stable"] for x in loop["around"])
        s["inertia"] = {"least": least, "most": most, "tuned": whole}
        s["text"] = (
            f"PID for the shoulder: kp {loop['gains']['kp']:.3g}, ki {loop['gains']['ki']:.3g}, "
            f"kd {loop['gains']['kd']:.3g} (N·m per rad); "
            + (f"tuned for {whole:.2g} kg·m² and stable for half to twice of it; the arm has "
               f"{least:.2g} (folded, empty) to {most:.2g} (stretched, loaded)." if ok
               else "not shown to be stable for every inertia the arm can have.")
        )  # fmt: skip
        run.check("phase", "Phase margin of the shoulder loop",
                  ok and loop["margins"]["phase_margin_deg"] >= 45,
                  loop["margins"]["phase_margin_deg"], 45, "°", "linear model")  # fmt: skip
    s = run.stage("power", "Battery")
    rows, cycle = [], 1.5 * n.move_s
    for name, x in axes.items():
        rows.append(
            f"{name}, {max(0.1, x['joule'] / cycle):.4g}, 1, "
            f"{max(0.2, x['peak_a'] * x['volts']):.4g}, 0.93"
        )
    battery = None
    if rows:
        got = await run.call(
            s, "system.power",
            {"loads": "; ".join([*rows, "controllers, 6, 1, 10, 0.9"]), "volts": 24.0,
             "hours": n.hours, "lowest_v": 18.0, "highest_v": 30.0, "wire_m": 1.0},
        )  # fmt: skip
        if got:
            battery = got["battery"]
            s.update(battery={k: x for k, x in battery.items() if not isinstance(x, (dict, list))},
                     budget=got["budget"], wire=got["wire"])  # fmt: skip
            s["text"] = s["calls"][-1]["text"]
            run.check("hours", "Running time", battery["hours_with_reserve"] >= n.hours,
                      battery["hours_with_reserve"], n.hours, "h",
                      "all axes always in the worst position, 20 % reserve")  # fmt: skip
    s = run.stage("heat", "Heat")
    parts, links = [], []
    for name, x in axes.items():
        drv: arm.Drive = getattr(d, name)
        loss = x["loss"]
        area, warm = arm.surface(drv), loss["gear_w"] + loss["idle_w"]
        parts += [f"{name} winding, {loss['copper_w']:.4g}, {drv.mass_kg * 80:.4g}, 125",
                  f"{name} housing, {warm:.4g}, {drv.mass_kg * 380:.4g}, 80"]  # fmt: skip
        links += [
            f"{name} winding, {name} housing, {1 / drv.motor.r_winding_housing:.4g}",
            f"{name} housing, air, surface {area:.4g} {drv.length_mm / 1e3:.3g} 0.85",
        ]
    if parts:
        got = await run.call(
            s, "system.heat", {"parts": "; ".join(parts), "links": "; ".join(links), "air_c": 25.0}
        )
        if got:
            hot = [p for p in got["parts"] if "housing" in p["name"]]
            s["parts"] = got["parts"]
            s["text"] = s["calls"][-1]["text"]
            most = max(p["most_c"] for p in hot)
            run.check("heat", "Hottest drive housing", got["ok"], most, 80, "°C",
                      "losses of the winding, the gearbox and idle running; air at 25 °C, nothing "
                      "passed on into the arm; above 60 °C it needs a cover")  # fmt: skip
    return battery


async def _safety(run: _Run, d: arm.Design, a: ArmArgs) -> None:
    s = run.stage("person", "Person beside it")
    body = await run.call(s, "forge.body", {"action": "reach", "height_m": a.person_m})
    w, acc = arm.speed(d.need.move_s)
    way = arm.way_of(d)
    v, r = way["speed"], way["far_m"]
    stop = await run.call(
        s, "system.stop", {"speed": round(v, 4), "brake": round(acc * v / w, 4),
                           "delays_ms": "30, 20, 50"},
    )  # fmt: skip
    if body and stop:
        far = 1.6 * stop["stop_s"] + r + body["max_reach_m"]
        s.update(reach_m=body["max_reach_m"], stop_s=stop["stop_s"], way_m=stop["way"],
                 distance_m=far, tip_speed=v, far_m=r,
                 logic={"ok": stop["logic"]["ok"]})  # fmt: skip
        s["text"] = (
            f"With all axes at full speed the payload moves at up to {v:.2g} m/s, {r:.2f} m from "
            f"the axis, and stops within {stop['stop_s']:.2g} s and {stop['way']:.2g} m. A person "
            f"({a.person_m:g} m tall) reaches {body['max_reach_m']:.2g} m. Something that notices "
            f"people, such as a light curtain or a gate switch, must stop the arm at {far:.2f} m "
            "from the axis or farther (walking speed 1.6 m/s). This design has no such device: "
            "without one nobody may be near the running arm. Own estimate, no safety approval."
        )
    s = run.stage("failures", "Failures")
    fmea = await run.call(
        s, "system.failures",
        {"parts": "shoulder drive, motor; shoulder gearbox, gearbox; holding brakes, brake; "
                  "elbow drive, motor; links, structure; battery, battery; wiring, wiring; "
                  "controller, controller; encoders, sensor; emergency stop, emergency_stop"},
    )  # fmt: skip
    live = await run.call(
        s, "system.reliability",
        {"blocks": "motors, 5, 3, 3; gearboxes, 3, 3, 3; drivers, 8, 3, 3; encoders, 10, 3, 3; "
                   "controller, 4; battery, 12", "hours": 1000.0},
    )  # fmt: skip
    if fmea and live:
        s.update(count=fmea["count"], first=fmea["rows"][:6], survives=live["survives"])
        s["text"] = (
            f"{sum(fmea['count'].values())} ways to fail, {fmea['count']['high']} of high "
            f"priority. {live['survives']:.1%} chance to work through 1000 h (typical rates)."
        )


async def _workshop(run: _Run, d: arm.Design) -> dict[str, Any]:
    s = run.stage("workshop", "Drawings and manufacture")
    parts = arm.parts(d)
    names = [n for n in parts if n != "flange"]
    # H7 holes for the pins where a link carries one
    fit = {f"{d.pin_mm:g}": "H7"}
    jobs = [
        run.call(s, "forge.drawing", {"part": parts[n], "title": n.replace("_", " "),
                                      **({"fits": fit} if "arm" in n else {})})
        for n in names
    ]  # fmt: skip
    costs = [run.call(s, "forge.make", {"part": p, "process": "milling"}) for p in parts.values()]
    got = await _together(*jobs, *costs)
    s["drawings"] = [
        {"part": n, "job": g["job"]} for n, g in zip(names, got, strict=False) if g and "job" in g
    ]
    made = {n: g for n, g in zip(parts, got[len(names) :], strict=True) if g}
    bad = [f"{n}: {f['text']}" for n, g in made.items() for f in g["findings"] if not f["ok"]]
    s["findings"] = bad
    s["costs"] = {n: {"usd": g["cost_usd"], "minutes": g["minutes"]} for n, g in made.items()}
    s["text"] = f"{len(s['drawings'])} drawings; parts to be milled: " + (
        "; ".join(bad) if bad else "nothing found against making them"
    )
    s["text"] += "."
    run.check("mill", "Parts can be milled", not bad and len(made) == len(parts), len(bad), 0, "",
              "geometry checked against usual shop limits")  # fmt: skip
    return made


async def _design(run: _Run, need: arm.Need, a: ArmArgs) -> tuple[Any, ...]:
    metal = await _material(run)
    try:
        d = arm.first(need, metal)
    except ValueError as exc:
        raise ToolError("invalid_params", str(exc)) from exc
    await _section(run, d)
    cad = await _cad(run, d)
    axes = await _drives(run, d, cad)
    await _motion(run, d, axes)
    battery = await _electrics(run, d, axes)
    await _safety(run, d, a)
    made = await _workshop(run, d)
    return d, metal, cad, battery, made


async def _arm(a: ArmArgs, ctx: ToolContext) -> ForgeOut:
    if ctx.lab is None or ctx.lab.tools is None or ctx.forge is None:
        raise ToolError("unavailable", "the design chain is not configured", status=503)
    if a.upper_mm is not None and not 0.35 * a.reach_mm <= a.upper_mm <= 0.7 * a.reach_mm:
        raise ToolError(
            "invalid_params",
            f"an upper arm of {a.upper_mm:g} mm does not suit a reach of {a.reach_mm:g} mm: "
            f"{0.35 * a.reach_mm:.0f} to {0.7 * a.reach_mm:.0f} mm fit",
        )
    need = arm.Need(
        a.reach_mm, a.payload_kg, a.move_s, a.hours, a.sag_mm or a.reach_mm / 500, a.safety,
        a.upper_mm,
    )  # fmt: skip
    if not _ONE.acquire(blocking=False):  # it keeps the solvers busy for a minute
        raise ToolError("busy", "another arm is being designed; try again in a minute")
    search: asyncio.Task[None] | None = None
    run = _Run(ctx)
    try:
        s = await _sources_stage(run)
        if a.literature:
            search = asyncio.create_task(_literature(run, s))
        d, metal, cad, battery, made = await _design(run, need, a)
        run.finished = True
        if search is not None:
            await search
    finally:
        if search is not None and not search.done():
            search.cancel()
            await asyncio.gather(search, return_exceptions=True)
        _ONE.release()
    rows = arm.bom(d, made, cad, battery)
    kg, usd = arm.total(rows)
    ok = all(c["ok"] for c in run.checks) and all(s["status"] != "failed" for s in run.stages)
    data: dict[str, Any] = {
        "need": {"reach_mm": need.reach_mm, "payload_kg": need.payload_kg, "move_s": need.move_s,
                 "hours": need.hours, "sag_mm": need.sag_mm, "safety": need.safety},
        "design": {"material": metal.name, "height_mm": d.height_mm, "thick_mm": d.thick_mm,
                   "upper_mm": need.upper_mm, "fore_mm": need.fore_mm, "pin_mm": d.pin_mm,
                   "column_mm": d.column_mm, "axis_z_mm": d.axis_z},
        "stages": run.stages, "checks": run.checks, "bom": rows,
        "mass_kg": kg, "cost_usd": usd, "ok": ok, "open": report.OPEN,
    }  # fmt: skip
    # the report lies beside the assembly it describes
    job = next(c["job"] for s in run.stages if s["key"] == "cad" for c in s["calls"])
    store = ctx.forge.runner.artifacts
    text = report.write(data, datetime.now(UTC).date().isoformat())
    files = [
        store.put_text(job, "report.md", text),
        store.put_text(job, "parts.csv", arm.csv(rows)),
    ]
    data["job"] = job
    missed = [c["what"] for c in run.checks if not c["ok"]]
    return ForgeOut(
        tool=TID,
        verdict="verified" if ok else "not_verified",
        data=data,
        artifacts=[f for f in files if f],
        text=(
            f"Robot arm, {need.reach_mm:g} mm reach, {need.payload_kg:g} kg: {metal.name} bars "
            f"{d.height_mm:g} × {d.thick_mm:g} mm, {kg:.1f} kg with battery, about "
            f"{usd:.0f} USD of parts. "
            + (
                f"All {len(run.checks)} checks are met. "
                if ok
                else f"Not met: {', '.join(missed) or 'a stage failed'}. "
            )
            + NOTE
        ),
    )


def _scope(_a: Any, _ctx: ToolContext) -> list[tuple[str, str | None]]:
    return [(CAP, None)]


def machine_tools() -> list[Tool]:
    return [
        Tool(
            define(
                id=TID,
                name="Robot arm design",
                category="engineering",
                description="Design a small three-axis robot arm from reach and payload in one "
                "go: material, drives, sizing by finite elements, CAD assembly, motion, "
                "controller, battery, heat, failure analysis, drawings, parts list, report.",
                input_model=ArmArgs,
                output_model=ForgeOut,
                capabilities=(CAP,),
                risk=1,
                side_effect="compute",
                status="implemented",
                timeout_s=300.0,
                version="0.5.0",
                limits=Limits(max_output_bytes=2_000_000),
                documentation="Every step is a tool call of its own, decided by Guardian. "
                "Methods, checks and limits in docs/machine.md.",
            ),
            ArmArgs,
            ForgeOut,
            _arm,
            _scope,
            _sources,
            _health,
        )
    ]


ARGS: dict[str, type[Args]] = {"arm": ArmArgs}
