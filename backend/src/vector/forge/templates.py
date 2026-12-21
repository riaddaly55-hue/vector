"""Generic textbook assemblies for the CAD engine (pure data builders, no project presets).

``two_bar_linkage(...)`` is a pin-jointed pair of flat bars: two plates with round bosses in
parallel planes, joined by a clearance-fit pin. The second bar turns about the pin axis.

``robot_arm(...)`` is a small three-joint articulated arm: a fixed base, a turret that yaws about
the vertical axis, an upper arm and a forearm that pitch about horizontal axes, and a tool
flange. The links sit beside each other in parallel planes, so they clear one another over
their joint ranges.

Both builders only produce an ``AssemblySpec`` dict. Every number in a result comes from the
CAD engine.
"""

from __future__ import annotations

from typing import Any


def _bar(
    name: str,
    *,
    length: float,
    width: float,
    thickness: float,
    boss_radius: float,
    bore: float,
    material: str,
    color: str,
    distal_boss: bool,
) -> dict[str, Any]:
    """A flat bar along +Z in the XZ plane (thickness along Y) with a bored boss at the origin
    and, if ``distal_boss``, a second bored boss at ``z = length``."""
    t = thickness
    cut_bore = {
        "op": "extrude",
        "plane": "XZ",
        "profile": {"kind": "circle", "radius": bore / 2},
        "distance": t,
        "both": True,
        "mode": "cut",
    }
    features: list[dict[str, Any]] = [
        {"op": "box", "x": width, "y": t, "z": length, "centered": True},
        {"op": "transform", "translate": [0, 0, length / 2]},
    ]
    if distal_boss:
        features += [
            {"op": "transform", "translate": [0, 0, -length]},
            {"op": "cylinder", "radius": boss_radius, "height": t, "axis": "Y"},
            cut_bore,
            {"op": "transform", "translate": [0, 0, length]},
        ]
    features += [
        {"op": "cylinder", "radius": boss_radius, "height": t, "axis": "Y"},
        cut_bore,
        {  # lightening slot along the bar
            "op": "extrude",
            "plane": "XZ",
            "profile": {
                "kind": "slot",
                "length": max(length * 0.4, 10.0),
                "width": width * 0.4,
                "center": [0, length * 0.5],
                "angle": 90,
            },
            "distance": t,
            "both": True,
            "mode": "cut",
        },
        {"op": "fillet", "radius": min(2.0, t / 4), "edges": "|Y"},
    ]
    return {"name": name, "material": material, "color": color, "features": features}


def _pin(
    name: str, diameter: float, clearance: float, length: float, material: str
) -> dict[str, Any]:
    return {
        "name": name,
        "material": material,
        "color": "#9a9a9a",
        "features": [
            {
                "op": "cylinder",
                "radius": (diameter - clearance) / 2,
                "height": length,
                "axis": "Y",
            }
        ],
    }


def two_bar_linkage(
    *,
    length_a_mm: float = 200.0,
    length_b_mm: float = 160.0,
    width_mm: float = 24.0,
    thickness_mm: float = 6.0,
    boss_radius_mm: float = 18.0,
    pin_diameter_mm: float = 8.0,
    clearance_mm: float = 0.1,
    gap_mm: float = 1.0,
    lower_deg: float = -150.0,
    upper_deg: float = 150.0,
    bar_material: str = "al6061-t6",
    pin_material: str = "steel-4340",
) -> dict[str, Any]:
    t = thickness_mm
    common: dict[str, Any] = {
        "width": width_mm,
        "thickness": t,
        "boss_radius": boss_radius_mm,
        "bore": pin_diameter_mm,
        "material": bar_material,
        "distal_boss": False,
    }
    pin_len = 2 * t + gap_mm + 2  # 1 mm proud of each outer face
    return {
        "name": "two_bar_linkage",
        "unit": "mm",
        "instances": [
            {"name": "bar_a", "part": _bar("bar_a", length=length_a_mm, color="#d9a441", **common)},
            {
                "name": "bar_b",
                "part": _bar("bar_b", length=length_b_mm, color="#c27c1e", **common),
                "parent": "bar_a",
                "joint": {
                    "type": "revolute",
                    "origin": [0, t + gap_mm, 0],
                    "axis": [0, 1, 0],
                    "child_axis": [0, 1, 0],
                    "lower": lower_deg,
                    "upper": upper_deg,
                    "value": 90.0,
                },
            },
            {
                "name": "pin",
                "part": _pin("pin", pin_diameter_mm, clearance_mm, pin_len, pin_material),
                "parent": "bar_a",
                "joint": {"type": "fixed", "origin": [0, (t + gap_mm) / 2, 0]},
            },
        ],
        "check_poses": [{"bar_b": lower_deg}, {"bar_b": 0.0}, {"bar_b": upper_deg}],
    }


def robot_arm(
    *,
    base_radius_mm: float = 60.0,
    base_height_mm: float = 30.0,
    column_height_mm: float = 150.0,
    upper_arm_mm: float = 250.0,
    forearm_mm: float = 200.0,
    link_width_mm: float = 36.0,
    link_thickness_mm: float = 10.0,
    boss_radius_mm: float = 24.0,
    pin_diameter_mm: float = 10.0,
    link_material: str = "al6061-t6",
    base_material: str = "steel-1018",
) -> dict[str, Any]:
    t = link_thickness_mm
    gap = 1.0
    col = 30.0  # square column section
    turret_h = 20.0
    # turret frame: z = 0 at the underside of the turret disc
    shoulder_z = turret_h + column_height_mm - boss_radius_mm
    bar: dict[str, Any] = {
        "width": link_width_mm,
        "thickness": t,
        "boss_radius": boss_radius_mm,
        "bore": pin_diameter_mm,
        "material": link_material,
    }
    return {
        "name": "robot_arm",
        "unit": "mm",
        "instances": [
            {
                "name": "base",
                "part": {
                    "name": "base",
                    "material": base_material,
                    "color": "#3a3a3a",
                    "features": [
                        {"op": "cylinder", "radius": base_radius_mm, "height": base_height_mm},
                        {"op": "transform", "translate": [0, 0, base_height_mm / 2]},
                    ],
                },
            },
            {
                "name": "turret",
                "part": {
                    "name": "turret",
                    "material": link_material,
                    "color": "#6b6b6b",
                    "features": [
                        {"op": "box", "x": col, "y": col, "z": column_height_mm},
                        {
                            "op": "transform",
                            "translate": [0, 0, (turret_h + column_height_mm) / 2],
                        },
                        {"op": "cylinder", "radius": base_radius_mm - 10, "height": turret_h},
                        {"op": "transform", "translate": [0, 0, turret_h / 2]},
                    ],
                },
                "parent": "base",
                "joint": {
                    "type": "revolute",
                    "origin": [0, 0, base_height_mm + 0.5],
                    "axis": [0, 0, 1],
                    "lower": -170.0,
                    "upper": 170.0,
                },
            },
            {
                "name": "upper_arm",
                "part": _bar(
                    "upper_arm", length=upper_arm_mm, color="#d9a441", distal_boss=True, **bar
                ),
                "parent": "turret",
                "joint": {
                    "type": "revolute",
                    "origin": [0, col / 2 + gap + t / 2, shoulder_z],
                    "axis": [0, 1, 0],
                    "child_axis": [0, 1, 0],
                    "lower": -90.0,
                    "upper": 90.0,
                    "value": 30.0,
                },
            },
            {
                "name": "forearm",
                "part": _bar(
                    "forearm", length=forearm_mm, color="#c27c1e", distal_boss=False, **bar
                ),
                "parent": "upper_arm",
                "joint": {
                    "type": "revolute",
                    "origin": [0, t + gap, upper_arm_mm],
                    "axis": [0, 1, 0],
                    "child_axis": [0, 1, 0],
                    "lower": -135.0,
                    "upper": 135.0,
                    "value": 60.0,
                },
            },
            {
                "name": "flange",
                "part": {
                    "name": "tool_flange",
                    "material": link_material,
                    "color": "#9a9a9a",
                    "features": [{"op": "cylinder", "radius": 20, "height": 10}],
                },
                "parent": "forearm",
                "joint": {"type": "fixed", "origin": [0, 0, forearm_mm + 5]},
            },
        ],
        "check_poses": [
            {"turret": 90.0, "upper_arm": -90.0, "forearm": 135.0},
            {"turret": -90.0, "upper_arm": 90.0, "forearm": -135.0},
        ],
    }
