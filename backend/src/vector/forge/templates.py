"""Parametric templates for the wearable-suit engineering chain (pure data builders).

``knee_joint(...)`` returns an ``AssemblySpec`` dict for a passive or actuated exoskeleton knee:
a thigh link and a shank link (plates with round bosses), an axle pin with a clearance fit, an
actuator housing beside the thigh boss, and thigh and shank cuffs (C-shaped bands joined to the
links by brackets). The shank turns about the pin axis (knee flexion, 0° straight leg). The
template only produces a specification. Every number in a result comes from the CAD engine.
"""

from __future__ import annotations

from typing import Any


def knee_joint(
    *,
    thigh_length_mm: float = 380.0,
    shank_length_mm: float = 360.0,
    link_width_mm: float = 32.0,
    link_thickness_mm: float = 10.0,
    boss_radius_mm: float = 26.0,
    pin_diameter_mm: float = 12.0,
    clearance_mm: float = 0.1,
    cuff_inner_radius_mm: float = 65.0,
    cuff_thickness_mm: float = 4.0,
    cuff_height_mm: float = 50.0,
    actuator_diameter_mm: float = 70.0,
    actuator_length_mm: float = 55.0,
    link_material: str = "al7075-t6",
    pin_material: str = "steel-4340",
    cuff_material: str = "pa12-sls",
    actuator_density_kg_m3: float = 3000.0,
    flexion_max_deg: float = 120.0,
) -> dict[str, Any]:
    t = link_thickness_mm
    gap = 1.0
    pin_len = 2 * t + gap + 2.0  # 1 mm proud of each outer face
    bore = pin_diameter_mm

    def link(name: str, length: float, down: bool, color: str) -> dict[str, Any]:
        sign = -1.0 if down else 1.0
        return {
            "name": name,
            "material": link_material,
            "color": color,
            "features": [
                {  # the bar, along +Z (thigh) or -Z (shank), in the XZ plane, thickness in Y
                    "op": "box",
                    "x": link_width_mm,
                    "y": t,
                    "z": length,
                    "centered": True,
                },
                {"op": "transform", "translate": [0, 0, sign * length / 2]},
                {"op": "cylinder", "radius": boss_radius_mm, "height": t, "axis": "Y"},
                {  # pin bore through the boss (along Y)
                    "op": "extrude",
                    "plane": "XZ",
                    "profile": {"kind": "circle", "radius": bore / 2},
                    "distance": t,
                    "both": True,
                    "mode": "cut",
                },
                {  # lightening slot in the bar
                    "op": "extrude",
                    "plane": "XZ",
                    "profile": {
                        "kind": "slot",
                        "length": max(length * 0.45, 10.0),
                        "width": link_width_mm * 0.4,
                        "center": [0, sign * length * 0.5],
                        "angle": 90,
                    },
                    "distance": t,
                    "both": True,
                    "mode": "cut",
                },
                {"op": "fillet", "radius": 2.0, "edges": "|Y"},
            ],
        }

    bracket_len = 2 * t + gap + 4.0  # clears the other link's plate

    def cuff(name: str) -> dict[str, Any]:
        """A half band around the leg (leg axis = local Z through the origin), on the side
        toward the link (-Y), with a bracket reaching the link face."""
        r0, r1 = cuff_inner_radius_mm, cuff_inner_radius_mm + cuff_thickness_mm
        h = cuff_height_mm
        return {
            "name": name,
            "material": cuff_material,
            "color": "#8a5a2b",
            "features": [
                {"op": "extrude", "profile": {"kind": "circle", "radius": r1}, "distance": h},
                {
                    "op": "extrude",
                    "profile": {"kind": "circle", "radius": r0},
                    "distance": h,
                    "mode": "cut",
                },
                {  # keep the half toward the link
                    "op": "extrude",
                    "profile": {
                        "kind": "rect",
                        "width": 2 * r1 + 2,
                        "height": r1 + 1,
                        "center": [0, (r1 + 1) / 2],
                    },
                    "distance": h,
                    "mode": "cut",
                },
                {  # bracket: from the band (overlapping 2 mm) to the link face
                    "op": "extrude",
                    "profile": {
                        "kind": "rect",
                        "width": 24,
                        "height": bracket_len + 2,
                        "center": [0, -(r1 + bracket_len / 2) + 1],
                    },
                    "distance": h,
                },
                {"op": "fillet", "radius": 1.0, "edges": "|Z"},
            ],
        }

    # the leg axis is beside the links on the +Y side; the cuff bracket meets the link face
    leg_offset = t / 2 + bracket_len + cuff_inner_radius_mm + cuff_thickness_mm
    return {
        "name": "exo_knee",
        "unit": "mm",
        "instances": [
            {"name": "thigh", "part": link("thigh_link", thigh_length_mm, False, "#d9a441")},
            {
                "name": "shank",
                "part": link("shank_link", shank_length_mm, True, "#c27c1e"),
                "parent": "thigh",
                "joint": {
                    "type": "revolute",
                    "origin": [0, t + gap, 0],
                    "axis": [0, 1, 0],
                    "child_axis": [0, 1, 0],
                    "lower": 0.0,
                    "upper": flexion_max_deg,
                    "value": 0.0,
                },
            },
            {
                "name": "pin",
                "part": {
                    "name": "axle_pin",
                    "material": pin_material,
                    "color": "#9a9a9a",
                    "features": [
                        {
                            "op": "cylinder",
                            "radius": (pin_diameter_mm - clearance_mm) / 2,
                            "height": pin_len,
                            "axis": "Y",
                        }
                    ],
                },
                "parent": "thigh",
                "joint": {"type": "fixed", "origin": [0, (t + gap) / 2, 0]},
            },
            {
                "name": "actuator",
                "part": {
                    "name": "actuator_housing",
                    "density_kg_m3": actuator_density_kg_m3,
                    "color": "#3a3a3a",
                    "features": [
                        {
                            "op": "cylinder",
                            "radius": actuator_diameter_mm / 2,
                            "height": actuator_length_mm,
                            "axis": "Y",
                        },
                        {"op": "fillet", "radius": 3.0},
                    ],
                },
                "parent": "thigh",
                "joint": {
                    "type": "fixed",
                    "origin": [0, -(t / 2 + 1.5 + actuator_length_mm / 2), 0],
                },
            },
            {
                "name": "thigh_cuff",
                "part": cuff("thigh_cuff"),
                "parent": "thigh",
                "joint": {
                    "type": "fixed",
                    "origin": [0, leg_offset, thigh_length_mm * 0.6],
                },
            },
            {
                "name": "shank_cuff",
                "part": cuff("shank_cuff"),
                "parent": "shank",
                "joint": {
                    "type": "fixed",
                    "origin": [0, leg_offset, -shank_length_mm * 0.6 - cuff_height_mm],
                },
            },
        ],
        "check_poses": [{"shank": 60.0}, {"shank": flexion_max_deg}],
    }
