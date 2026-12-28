"""The six-axis arm of the studio from one request: gearboxes, load and pace of its pick and place.

The digital-twin file of a build (masses, centres of mass and inertias of the CAD solids, joints,
drives) is all this needs. Hand formulas only; ``vector.tools.studio`` lets MuJoCo, CalculiX and
OpenCascade check them."""

from __future__ import annotations

import itertools
import math
from typing import Any

G = 9.80665
RATIOS = (10.0, 20.0, 30.0, 50.0, 80.0, 100.0)
EFFICIENCY = 0.8  # of a planetary gearbox, assumed
SHARE = 0.5  # of the drive's torque, at most, to hold the arm still
RPM = 600.0  # of a stepper: up to here it keeps about half its holding torque (typical)
HERTZ = 16.0  # of the position loops of the servos
HANG = 0.025  # m from the lip of the cup to the middle of the payload
POINTS = 190  # of the planned motion, at most (the simulator takes 200)

Vec = tuple[float, float, float]


def _turn(axis: list[float], deg: float, v: Vec) -> Vec:
    """v turned about a unit axis (Rodrigues)."""
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    x, y, z = axis
    d = (x * v[0] + y * v[1] + z * v[2]) * (1 - c)
    cross = (y * v[2] - z * v[1], z * v[0] - x * v[2], x * v[1] - y * v[0])
    a, b, e = (v[k] * c + cross[k] * s + axis[k] * d for k in range(3))
    return a, b, e


def _out(chain: list[dict[str, Any]], angles: dict[str, float], p: Vec, point: bool = True) -> Vec:
    """A point (or direction) of a link, given at rest, where the joints of the chain put it.
    The chain runs from the link's own joint to the base."""
    for j in chain:
        o = j["pos"] if point else (0.0, 0.0, 0.0)
        x, y, z = _turn(j["axis"], angles.get(j["name"], 0.0),
                        (p[0] - o[0], p[1] - o[1], p[2] - o[2]))  # fmt: skip
        p = (x + o[0], y + o[1], z + o[2])
    return p


def _chains(model: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    by = {b["name"]: b for b in model["bodies"]}
    out = {}
    for name in by:
        chain, b = [], by[name]
        while b.get("joint"):
            chain.append(b["joint"])
            b = by[b["parent"]]
        out[name] = chain
    return out


def loaded(model: dict[str, Any], payload_kg: float) -> dict[str, Any]:
    """The twin with the payload hanging at the cup of the last link."""
    if payload_kg <= 0:
        return model
    last = model["bodies"][-1]
    box = last["geoms"][0]
    x, y, _ = last["joint"]["pos"]
    at = [x, y, box["pos"][2] - box["size"][2] - HANG]
    i = payload_kg * (2 * HANG) ** 2 / 6  # a cube of 50 mm
    load = {
        "name": "payload", "parent": last["name"],
        "inertial": {"mass": payload_kg, "pos": at, "inertia": [i, i, i, 0.0, 0.0, 0.0]},
        "geoms": [{"type": "box", "size": [HANG] * 3, "pos": at}],
    }  # fmt: skip
    return {**model, "bodies": [*model["bodies"], load]}


def gravity(model: dict[str, Any], angles: dict[str, float]) -> dict[str, float]:
    """Torque each joint needs to hold the arm still, N·m: axis · Σ lever × weight."""
    chains = _chains(model)
    for b in model["bodies"]:
        if not b.get("joint"):  # fixed to its parent
            chains[b["name"]] = chains.get(b.get("parent") or "", [])
    where = [
        (_out(chains[b["name"]], angles, tuple(b["inertial"]["pos"])), b["inertial"]["mass"],
         {j["name"] for j in chains[b["name"]]})
        for b in model["bodies"]
    ]  # fmt: skip
    out = {}
    for b in model["bodies"]:
        j = b.get("joint")
        if not j:
            continue
        above = chains[b["name"]][1:]
        o = _out(above, angles, tuple(j["pos"]))
        ax = _out(above, angles, tuple(j["axis"]), point=False)
        # weight pulls with (0, 0, −m g): lever × weight = (−ly m g, lx m g, 0)
        pull = sum(
            m * G * (-ax[0] * (p[1] - o[1]) + ax[1] * (p[0] - o[0]))
            for p, m, moved in where
            if j["name"] in moved
        )
        out[j["name"]] = -pull
    return out


def _eased(keys: list[dict[str, Any]], t: float) -> dict[str, float]:
    """The pose at time t, eased between keys as the studio plays it (the same rule as
    ``forge.designs.check.at_time``, which a test holds to be equal)."""
    if t <= keys[0]["t"]:
        return dict(keys[0]["angles"])
    for a, b in itertools.pairwise(keys):
        if t <= b["t"]:
            u = 0.5 - 0.5 * math.cos(math.pi * (t - a["t"]) / max(b["t"] - a["t"], 1e-9))
            names = a["angles"].keys() | b["angles"].keys()
            return {
                n: a["angles"].get(n, 0.0) * (1 - u) + b["angles"].get(n, 0.0) * u for n in names
            }
    return dict(keys[-1]["angles"])


def pace(keys: list[dict[str, Any]]) -> dict[str, float]:
    """The highest speed of each joint, degrees a second, for moves that start and end gently."""
    out: dict[str, float] = {}
    for a, b in itertools.pairwise(keys):
        for n, v in b["angles"].items():
            w = abs(v - a["angles"].get(n, 0.0)) / (b["t"] - a["t"]) * math.pi / 2
            out[n] = max(out.get(n, 0.0), w)
    return out


def size(twin: dict[str, Any], keys: list[dict[str, Any]], payload_kg: float) -> dict[str, Any]:
    """The smallest gearbox (one ratio for every motor that has none) that holds the arm with
    half its torque anywhere on the way, and how much slower the way has to be for the motors."""
    model = loaded(twin["model"], payload_kg)
    end = keys[-1]["t"]
    need: dict[str, float] = {}
    worst: dict[str, dict[str, float]] = {}
    for k in range(round(end / 0.1) + 1):
        now = _eased(keys, k * 0.1)
        for n, v in gravity(model, now).items():
            if abs(v) > need.get(n, -1.0):
                need[n], worst[n] = abs(v), now
    rows = {x["joint"]: x for x in twin["links"] if x["joint"]}
    geared = {n for n, x in rows.items() if x["drive_has_gears"]}

    def limit(n: str, ratio: float) -> float:
        got = float(rows[n]["torque_limit_nm"] or 0.0)
        return got if n in geared else got * ratio * EFFICIENCY

    def share(ratio: float) -> float:
        return max(v / max(limit(n, ratio), 1e-9) for n, v in need.items())

    ratio = next((r for r in RATIOS if share(r) <= SHARE), RATIOS[-1])
    speed = pace(keys)
    rpm = {n: w / 6 * ratio for n, w in speed.items() if n in rows and n not in geared}
    slower = max(1.0, max(rpm.values(), default=0.0) / RPM)
    slower = math.ceil(slower * 20) / 20
    return {
        "ratio": ratio, "share": share(ratio), "slower": slower, "seconds": end * slower,
        "rpm": max(rpm.values(), default=0.0) / slower,
        "hold_nm": need, "worst": worst, "limit_nm": {n: limit(n, ratio) for n in need},
        "rpm_per_deg_s": {n: 0.0 if n in geared else ratio / 6 for n in need},
        "keys": [{"t": k["t"] * slower, "angles": k["angles"]} for k in keys],
    }  # fmt: skip


def geared(twin: dict[str, Any], ratio: float, payload_kg: float) -> dict[str, Any]:
    """The model with the gearboxes in: torque × ratio × efficiency, rotor inertia × ratio², and
    position loops of HERTZ, damped to stop without swinging."""
    rows = {x["joint"]: x for x in twin["links"] if x["joint"]}

    def rotor(n: str) -> float:
        x = rows[n]
        return float(x["drive_inertia_kg_m2"] or 0.0) * (1 if x["drive_has_gears"] else ratio**2)

    bodies = [
        {**b, "joint": {**b["joint"], "armature": rotor(b["joint"]["name"])}}
        if b.get("joint") else b
        for b in twin["model"]["bodies"]
    ]  # fmt: skip
    acts = []
    for a in twin["model"]["actuators"]:
        x = rows[a["joint"]]
        k = 1.0 if x["drive_has_gears"] else ratio * EFFICIENCY
        inertia = float(x["axis_inertia_kg_m2"] or 0.0) + rotor(a["joint"])
        kp = min(1e4, inertia * (2 * math.pi * HERTZ) ** 2)
        new = {**a, "kp": kp, "kv": 2 * math.sqrt(kp * inertia)}
        if a.get("forcerange"):
            new["forcerange"] = [v * k for v in a["forcerange"]]
        acts.append(new)
    return loaded({**twin["model"], "bodies": bodies, "actuators": acts}, payload_kg)


def controls(model: dict[str, Any], keys: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The way as points for the servos of the simulation."""
    names = {a["joint"]: a["name"] for a in model["actuators"]}
    end = keys[-1]["t"]
    n = min(round(end / 0.02), POINTS)
    return [
        {"t": end * k / n,
         "values": {names[j]: v for j, v in _eased(keys, end * k / n).items() if j in names}}
        for k in range(n + 1)
    ]  # fmt: skip


def lag(series: dict[str, list[float]], keys: list[dict[str, Any]]) -> tuple[str, float]:
    """The joint that was farthest from its plan at any time, and by how many degrees."""
    out = ("", 0.0)
    for i, t in enumerate(series["t"]):
        for j, want in _eased(keys, t).items():
            now = series.get(f"q:{j}")
            if now and abs(now[i] - want) > out[1]:
                out = (j, abs(now[i] - want))
    return out


def used(series: dict[str, list[float]], size: dict[str, Any]) -> tuple[str, float]:
    """The joint whose motor came nearest to what it can give at the speed it had, and the share.
    A stepper is taken to lose torque evenly down to half at RPM."""
    out = ("", 0.0)
    for j, limit in size["limit_nm"].items():
        for tau, w in zip(series.get(f"tau:{j}", []), series.get(f"qd:{j}", []), strict=True):
            fast = min(1.0, abs(w) * size["rpm_per_deg_s"][j] / RPM)
            share = abs(tau) / max(limit * (1 - 0.5 * fast), 1e-9)
            if share > out[1]:
                out = (j, share)
    return out


def parts(bom: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The design's parts list as the machine view and the report show it."""
    return [
        {
            "item": r["item"], "qty": r["qty"],
            "what": str(r.get("material") or r["kind"]).replace("_", " "),
            "kg": round(r["unit_mass_g"] / 1000, 5),
            "how": str(r.get("source") or "volume of the solid × density"),
        }
        for r in bom
    ]  # fmt: skip


def _cell(text: str) -> str:
    """A text that a spreadsheet would read as a formula stays a text."""
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def csv(rows: list[dict[str, Any]]) -> str:
    out = ["item,quantity,description,mass each (kg),basis of the mass"]
    for r in rows:
        item, what, how = (
            '"' + _cell(str(r[k])).replace('"', '""') + '"' for k in ("item", "what", "how")
        )
        out.append(f"{item},{r['qty']:g},{what},{r['kg']:g},{how}")
    return "\n".join([*out, f"total,,,{sum(r['qty'] * r['kg'] for r in rows):.3f},"]) + "\n"
