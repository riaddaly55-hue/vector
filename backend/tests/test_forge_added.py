"""Library parts added to a design: mates found in the CAD solids, overlap, mass and twin."""

from __future__ import annotations

import json
import math
import time
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("cadquery")

import vector.forge.catalog  # noqa: F401  (loads the op modules in the right order)
from vector.forge.added import AddedSpec, add_parts, node_name
from vector.forge.designs import arm6
from vector.forge.library import CATALOGUE, search
from vector.forge.library.build import build
from vector.forge.ops.design import op_build, part_props

HOLE = 95.0 - 14.0  # the base plate's corner hole (6.6 mm, M6 clearance) at the default size


def _part(component: str, key: str = "a", length: float | None = None, **mate: Any) -> AddedSpec:
    return AddedSpec(component=component, key=key, length=length, mate=mate or None)


def _centre(design: Any, name: str) -> tuple[float, float, float]:
    return part_props(next(p for p in design.parts if p.name == name))[1]


def test_every_library_part_lists_a_mass_that_matches_its_solid() -> None:
    rows = search()
    assert len(rows) == len(CATALOGUE) >= 60
    for row in rows:
        assert row["mass_g"] and row["mass_g"] > 0, row["id"]
        if CATALOGUE[row["id"]].mass_g is None:
            volume = sum(s.Volume() for _, s, _ in build(row["id"]))
            assert row["mass_g"] == pytest.approx(volume / 1000 * 7.85, rel=0.01), row["id"]


def test_a_screw_is_concentric_with_the_hole_and_follows_it() -> None:
    ring = {"kind": "axis", "normal": (0, 0, -1), "centre": (HOLE, -HOLE, 0), "radius": 3.3}
    for size, where in ((190.0, HOLE), (240.0, 240 / 2 - 14)):
        design = arm6.build({"plate_size": size})
        row = add_parts(design, [_part("screw_m5", host="base_plate", length=8.0, **ring)])[0]
        assert row["status"] == "mated" and row["link"] == "base"
        x, y, _ = _centre(design, "added_a/screw")
        assert (x, y) == (pytest.approx(where, abs=1e-6), pytest.approx(-where, abs=1e-6))
        box = design.parts[-1].shape.BoundingBox()
        # head under the plate, the 8 mm shank through it
        assert box.zmin == pytest.approx(-5.0, abs=1e-3)
        assert box.zmax == pytest.approx(8.0, abs=1e-3)
        # the hole already holds the plate's own M6 screw: that overlap is found and named
        assert row["overlaps"][0]["with"].startswith("screw_m6")


def test_a_part_on_a_face_sits_flush_without_overlap_and_moves_with_it() -> None:
    top = {"kind": "face", "normal": (1, 0, 0), "centre": (46, 0, 170), "offset": (0, 18, -2)}
    design = arm6.build({})
    row = add_parts(design, [_part("nut_m4", host="turret_cover", **top)])[0]
    assert row["status"] == "mated" and row["overlaps"] == []
    box = design.parts[-1].shape.BoundingBox()
    assert box.xmin == pytest.approx(46.0, abs=1e-6)
    assert box.xmax == pytest.approx(46.0 + 3.2, abs=1e-6)
    # frame, flip, depth and spin
    for over, lo, hi in (
        ({"flip": True}, 42.8, 46.0),
        ({"frame": "top"}, 46.0, 49.2),
        ({"depth": 5.0}, 51.0, 54.2),
    ):
        design = arm6.build({})
        add_parts(design, [_part("nut_m4", host="turret_cover", **top, **over)])
        box = design.parts[-1].shape.BoundingBox()
        assert (box.xmin, box.xmax) == (pytest.approx(lo, abs=1e-6), pytest.approx(hi, abs=1e-6))


def test_a_lost_face_and_a_free_part_stand_beside_the_design() -> None:
    design = arm6.build({})
    gone = {"kind": "face", "normal": (0.6, 0.0, 0.8), "centre": (0, 0, 0)}
    rows = add_parts(
        design,
        [
            _part("servo_mg996r", "lost", host="base_plate", **gone),
            _part("servo_mg996r", "free"),
            _part("washer_m3", "nohost", host="no_such_part", **gone),
        ],
    )
    assert [r["status"] for r in rows] == ["lost", "ground", "lost"]
    for r in rows:
        assert r["link"] == "base" and r["overlaps"] == []
    boxes = [p.shape.BoundingBox() for p in design.parts if p.name.startswith("added_")]
    assert min(b.xmin for b in boxes) > 95 and min(b.zmin for b in boxes) == pytest.approx(0.0)


@pytest.mark.parametrize("component", ["stepper", "bearing"])
def test_default_axis_frames(component: str) -> None:
    cid = next(c.id for c in CATALOGUE.values() if c.family == component)
    comp = CATALOGUE[cid]
    design = arm6.build({})
    ring = {"kind": "axis", "normal": (0, 0, 1), "centre": (HOLE, HOLE, 8), "radius": 3.3}
    add_parts(design, [_part(cid, host="base_plate", **ring)])
    zs = [p.shape.BoundingBox() for p in design.parts if p.name.startswith("added_a/")]
    lo, hi = min(b.zmin for b in zs), max(b.zmax for b in zs)
    if component == "bearing":  # flush in its seat
        assert (lo, hi) == (pytest.approx(8 - comp.dims["width"]), pytest.approx(8.0))
    else:  # the face on the plate, the shaft through it
        assert hi == pytest.approx(8 + comp.dims["body_length"], abs=1e-3)
        assert lo == pytest.approx(8 - comp.dims["shaft_length"], abs=2.1)


def test_specs_are_bounded() -> None:
    face = {"host": "base_plate", "kind": "face", "normal": (0, 0, 1), "centre": (0, 0, 8)}
    for bad in (
        {"component": "nope"},
        {"component": "nut_m3", "length": 10.0},
        {"component": "screw_m3", "length": 900.0},
        {"component": "nut_m3", "mate": {**face, "normal": (0, 0, 0)}},
        {"component": "nut_m3", "mate": {**face, "centre": (0, 0, math.inf)}},
        {"component": "nut_m3", "mate": {**face, "frame": "seat"}},
        {"component": "nut_m3", "key": "../x"},
    ):
        with pytest.raises(ValueError):
            AddedSpec.model_validate({"key": "a", **bad})


class _Ctx:
    def __init__(self, path: Path) -> None:
        self.job_dir = str(path)

    def keep(self, name: str) -> str:
        return name


def test_a_build_carries_added_parts_everywhere(tmp_path: Path) -> None:
    spec = {
        "key": "s1",
        "component": "servo_mg996r",
        "mate": {
            "host": "upper_arm_cover",
            "normal": (0, -1, 0),
            "centre": (0, -93.6, 290),
        },
    }
    results = {}
    for name, added in (("plain", []), ("with", [spec])):
        out = tmp_path / name
        out.mkdir()
        r = op_build({"quality": "draft", "added": added}, _Ctx(out))
        side = json.loads((out / "arm6.json").read_text())
        twin = json.loads((out / "arm6_twin.json").read_text())
        results[name] = (r, side, {x["link"]: x["mass_kg"] for x in twin["links"]})
    plain, full = results["plain"], results["with"]
    mass = CATALOGUE["servo_mg996r"].mass_g
    assert full[0]["mass_g"] - plain[0]["mass_g"] == pytest.approx(mass, abs=0.11)
    assert full[2]["link2"] - plain[2]["link2"] == pytest.approx(mass / 1000, abs=1e-3)
    assert any(n.startswith("added_s1/") for n in full[1]["tree"]["link2"])
    assert any(b["id"] == "servo_mg996r" for b in full[1]["bom"])
    assert full[1]["added"][0]["status"] == "mated"
    with pytest.raises(ValueError, match="own key"):
        op_build({"added": [spec, spec]}, _Ctx(tmp_path))


def test_dimensions_measure_the_geometry_they_drive() -> None:
    params = {k: v[0] for k, v in arm6.PARAMS.items()}
    for over in ({}, {"forearm_length": 250.0, "upper_arm_length": 180.0, "arm_width": 50.0}):
        design = arm6.build(over)
        want = {**params, **over}
        for d in design.dimensions:
            if d["kind"] != "radius":
                assert math.dist(d["from"], d["to"]) == pytest.approx(want[d["param"]])
        joints = {j.name: j.origin for j in design.joints}
        assert joints["J5"][0] - joints["J3"][0] == pytest.approx(want["forearm_length"])
        assert joints["J3"][2] - joints["J2"][2] == pytest.approx(want["upper_arm_length"])
        driven = {p for f in design.features for p in f["drives"].values()}
        assert driven == {d["param"] for d in design.dimensions} == set(want) - {"finish"}


def test_node_names_match_the_viewer() -> None:
    assert node_name("J1_motor_1/body") == "J1_motor_1body"
    assert node_name("a b[1].c:d") == "a_b1cd"


def test_a_default_build_is_quick_enough_for_live_edits(tmp_path: Path) -> None:
    op_build({"quality": "draft"}, _Ctx(tmp_path))  # memoised library parts, as a warm worker has
    t0 = time.perf_counter()
    op_build({"quality": "draft", "params": {"upper_arm_length": 251.0}}, _Ctx(tmp_path))
    assert time.perf_counter() - t0 < 12.0  # generous: CI machines are slower and shared
