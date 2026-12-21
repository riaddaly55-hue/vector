"""Frontend fixtures for the forge assembly viewer, generated from the engine's own joint maths.

The HUD (``frontend/src/forge/assemblyMath.ts``) must place parts exactly as the engine does.
These fixtures hold the engine's transforms; ``test_forge.py`` fails if they go stale, and
``python tests/forge_fixtures.py`` rewrites them.

* ``robotArm.fixture.json``   the generic three-joint robot arm template;
* ``mechanism.fixture.json``  a generic slider with a hinged link whose joint aligns a
                              non-default child axis, uses a child offset, a prismatic joint in
                              centimetres and a negative-axis revolute joint.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "src" / "forge"


def mechanism() -> dict[str, Any]:
    box = {"features": [{"op": "box", "x": 4, "y": 2, "z": 1}], "unit": "cm"}
    return {
        "name": "slider_link",
        "unit": "cm",
        "instances": [
            {"name": "rail", "part": {"name": "rail", **box}},
            {
                "name": "slider",
                "parent": "rail",
                "part": {"name": "slider", **box},
                "joint": {
                    "type": "prismatic",
                    "origin": [0, 0, 1],
                    "axis": [1, 0, 0],
                    "child_origin": [0.5, 0, -0.5],
                    "child_axis": [1, 0, 0],
                    "lower": -5,
                    "upper": 5,
                    "value": 1.5,
                },
            },
            {
                "name": "link",
                "parent": "slider",
                "part": {"name": "link", **box},
                "joint": {
                    "type": "revolute",
                    "origin": [1, 1, 0.5],
                    "axis": [0, -1, 0],
                    "child_origin": [-2, 0, 0],
                    "child_axis": [0, 0, 1],
                    "lower": -120,
                    "upper": 90,
                    "value": 30,
                },
            },
        ],
    }


def build(spec_dict: dict[str, Any], pose: dict[str, float], source: str) -> dict[str, Any]:
    import vector.forge.catalog  # noqa: F401  (loads the op modules in the right order)
    from vector.forge.cad_spec import AssemblySpec
    from vector.forge.ops.cad import joint_records, placements

    spec = AssemblySpec.model_validate(spec_dict)
    world = placements(spec, {})
    moved = placements(spec, pose)
    return {
        "source": source,
        "instances": [
            {"name": i.name, "parent": i.parent, "transform": world[i.name].tolist()}
            for i in spec.instances
        ],
        "joints": joint_records(spec),
        "pose2": {"values": pose, "transforms": {k: v.tolist() for k, v in moved.items()}},
    }


def fixtures() -> dict[str, dict[str, Any]]:
    from vector.forge.templates import robot_arm

    return {
        "robotArm.fixture.json": build(
            robot_arm(),
            {"turret": 40.0, "upper_arm": -25.0, "forearm": 70.0},
            "vector.forge robot_arm() template; engine placements() and joint_records()",
        ),
        "mechanism.fixture.json": build(
            mechanism(),
            {"slider": -3.25, "link": -75.0},
            "tests/forge_fixtures.py mechanism(); engine placements() and joint_records()",
        ),
    }


def write() -> None:
    for name, data in fixtures().items():
        (FRONTEND / name).write_text(json.dumps(data, indent=1) + "\n")


if __name__ == "__main__":
    write()
