"""Report of a machine design in Markdown."""

from __future__ import annotations

from typing import Any

OPEN = [
    "Nothing was built or measured. Values of drives, battery and prices are typical of their "
    "size, no maker's data: put in the data sheets of the parts bought.",
    "The gearboxes are single parts here; play, bearings, seals and the way the pins are fixed "
    "are not designed.",
    "The axle that carries the turret, mounting holes for the drives in the links, and guides for "
    "the cables are not designed.",
    "The elasticity of the gearboxes and pins is not in the sag; a planetary gearbox can add as "
    "much again at the flange.",
    "No device that notices people is part of the design. The distance for people holds only with "
    "one that stops the arm.",
    "Collisions were looked for in single positions, not on the way between them.",
    "Impacts, vibration of the arm and wear are not in the calculation.",
    "The emergency stop needs a check by a competent person before people work beside the arm.",
]


def _val(x: float | None, unit: str) -> str:
    return "–" if x is None else f"{x:.3g} {unit}".strip()


def checks(rows: list[dict[str, Any]]) -> list[str]:
    out = ["## Checks", "", "| Check | Value | Limit | Met | How |", "|---|---|---|---|---|"]
    return out + [
        f"| {c['what']} | {_val(c['value'], c['unit'])} | {_val(c['limit'], c['unit'])} | "
        f"{'yes' if c['ok'] else '**not checked**' if c['value'] is None else '**no**'} | "
        f"{c['how']} |"
        for c in rows
    ]


def steps(stages: list[dict[str, Any]]) -> list[str]:
    out = ["", "## Steps", ""]
    for i, s in enumerate(stages, 1):
        out += [f"### {i}. {s['title']} ({s['status']})", "", s["text"], ""]
        for c in s["calls"]:
            more = c.get("text") or c.get("why") or ""
            ref = f", files {c['job']}" if c.get("job") else ""
            out.append(f"- `{c['tool']}` {c['status']}{ref}: {more}")
        out.append("")
    return out


def studio(data: dict[str, Any], date: str) -> str:
    """Report of a studio run: the detailed six-axis arm from one request."""
    n = data["need"]
    out = [
        "# Six-axis arm: studio report", "",
        f"{date}. Made by VECTOR in {data['seconds']:.0f} s from one request. Calculated and "
        "simulated, not built or measured.", "",
        "## Result", "",
        f"- Sizes: {', '.join(f'{k} {v}' for k, v in data['sizes'].items())}.",
        f"- Payload {n['payload_kg']:g} kg; {data['mass_kg']:.2f} kg of arm ({data['basis']}).",
        *([f"- Added from the library: {', '.join(data['added'])}."] if data["added"] else []),
        f"- {sum(c['ok'] for c in data['checks'])} of {len(data['checks'])} checks are met.", "",
        *checks(data["checks"]), *steps(data["stages"]),
        "## Parts", "",
        "| Part | Number | Material or kind | kg | Mass from |", "|---|---|---|---|---|",
        *[f"| {r['item']} | {r['qty']:g} | {r['what']} | {r['kg']:g} | {r['how']} |"
          for r in data["bom"]],
        "", "## Not covered", "", *[f"- {x}" for x in data["open"]], "",
    ]  # fmt: skip
    return "\n".join(out)


def write(data: dict[str, Any], date: str) -> str:
    n, d = data["need"], data["design"]
    out = [
        "# Robot arm: design report",
        "",
        f"{date}. Made by VECTOR. Calculated and simulated, not built or measured.",
        "",
        "## Result",
        "",
        f"- Wanted: {n['reach_mm']:g} mm reach, {n['payload_kg']:g} kg, a quarter turn in "
        f"{n['move_s']:g} s, {n['hours']:g} h on the battery, at most {n['sag_mm']:.2g} mm of sag.",
        f"- Links of {d['material']}, {d['height_mm']:g} × {d['thick_mm']:g} mm, "
        f"{d['upper_mm']:g} and {d['fore_mm']:g} mm long; pins {d['pin_mm']:g} mm.",
        f"- {data['mass_kg']:.2f} kg with battery and electronics, about "
        f"{data['cost_usd']:.0f} USD (rough estimate).",
        f"- {sum(c['ok'] for c in data['checks'])} of {len(data['checks'])} checks are met.",
        "",
        *checks(data["checks"]),
        *steps(data["stages"]),
    ]
    out += [
        "## Parts",
        "",
        "| Part | Number | What | kg | USD | Cost |",
        "|---|---|---|---|---|---|",
    ]
    for r in data["bom"]:
        out.append(
            f"| {r['item']} | {r['qty']:g} | {r['what']} | {r['kg']:g} | {r['usd']:.0f} | "
            f"{r['how']} |"
        )
    out += ["", "## Not covered", "", *[f"- {x}" for x in data["open"]], ""]
    return "\n".join(out)
