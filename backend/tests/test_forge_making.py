"""Drawings and manufacture checks against sizes known in advance."""

from __future__ import annotations

import importlib.util
import math
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import pytest

from vector.forge import making_spec

needs_cad = pytest.mark.skipif(
    importlib.util.find_spec("cadquery") is None or importlib.util.find_spec("ezdxf") is None,
    reason="needs the forge group",
)
PLATE = {
    "name": "plate",
    "material": "al6061-t6",
    "features": [
        {"op": "box", "x": 100, "y": 60, "z": 10},
        {"op": "hole", "diameter": 10, "points": [[-35, -20], [35, 20]]},
        {"op": "hole", "diameter": 5, "depth": 4, "points": [[0, 0]]},
    ],
}


@pytest.fixture
def run(tmp_path: Path) -> Any:
    from vector.forge.catalog import OPERATIONS, JobContext

    def go(op: str, key: str, **spec: Any) -> dict[str, Any]:
        return OPERATIONS[op].run({key: spec}, JobContext(str(tmp_path), 60, lambda *a: ""))

    return go


def test_tolerance_tables() -> None:
    # ISO 2768-1 medium and ISO 286 as printed in machine element texts
    assert [making_spec.general(x, "m") for x in (3, 20, 100, 300, 900)] == [
        0.1,
        0.2,
        0.3,
        0.5,
        0.8,
    ]
    assert making_spec.general(100, "f") == 0.15 and making_spec.general(0.2, "m") is None
    assert [making_spec.hole(x, "H7") for x in (3, 6, 10, 18, 30, 50)] == [
        0.010, 0.012, 0.015, 0.018, 0.021, 0.025]  # fmt: skip


@needs_cad
def test_drawing_has_the_sizes_of_the_part(run: Any, tmp_path: Path) -> None:
    r = run("cad.drawing", "drawing", part=PLATE, fits={"10": "H7"}, title="Test plate")
    assert r["verified"], r["checks"]
    assert sorted(r["size_mm"]) == pytest.approx([10, 60, 100])
    holes = {(round(h["x"], 3), round(h["y"], 3)): h for h in r["holes"]}
    assert set(holes) == {(15, 10), (85, 50), (50, 30)}  # from the lower left corner
    assert holes[15, 10]["through"] and holes[15, 10]["tolerance"] == 0.015
    assert not holes[50, 30]["through"] and holes[50, 30]["depth"] == pytest.approx(4)
    assert r["mass_properties"]["mass_kg"] == pytest.approx(
        2.7e-6 * (60000 - 2 * math.pi * 25 * 10 - math.pi * 6.25 * 4), rel=2e-3)  # fmt: skip
    svg = next(tmp_path.rglob("drawing.svg")).read_text()
    ET.fromstring(svg)  # noqa: S314 - our own file
    assert "Test plate" in svg and "H7 (+0.015 / 0)" in svg
    assert next(tmp_path.rglob("drawing.dxf")).stat().st_size > 1000


def _table(folder: Path) -> str:
    return "".join(f.read_text() for f in sorted(folder.rglob("drawing*.svg")))


@needs_cad
def test_the_table_says_which_holes_go_through(run: Any, tmp_path: Path) -> None:
    def part(*features: Any) -> dict[str, Any]:
        return {"name": "part", "material": "al6061-t6", "features": list(features)}

    plate = {"op": "box", "x": 80, "y": 50, "z": 12}
    foot = {"op": "box", "x": 60, "y": 40, "z": 6}
    wall = {"op": "extrude", "profile": {"kind": "rect", "width": 6, "height": 40,
                                         "center": [-27, 0]}, "distance": 50}  # fmt: skip
    r = run("cad.drawing", "drawing", part=part(foot, wall, {"op": "hole", "diameter": 6,
            "points": [[15, 0]]}))  # fmt: skip
    assert r["verified"] and r["holes"][0]["through"]
    assert "through 6<" in _table(tmp_path)
    bore = {"op": "extrude", "plane": "XY", "profile": {"kind": "circle", "radius": 5.5},
            "distance": 6, "mode": "cut"}  # fmt: skip
    r = run("cad.drawing", "drawing", part=part(plate, {"op": "hole", "diameter": 6,
            "points": [[0, 0]]}, bore))  # fmt: skip
    by = {round(h["diameter"]): h for h in r["holes"]}
    assert by[6]["through"] and not by[11]["through"] and by[11]["depth"] == pytest.approx(6)
    r = run("cad.drawing", "drawing", part=part(plate, {"op": "hole", "diameter": 8,
            "points": [[10, 5]], "face": "<Z", "depth": 5}))  # fmt: skip
    assert r["holes"][0]["far_side"] and "far side" in _table(tmp_path)
    r = run("cad.drawing", "drawing", part=part(plate, {"op": "hole", "diameter": 8,
            "points": [[10, 5]], "depth": 5}))  # fmt: skip
    assert r["holes"][0]["depth"] == pytest.approx(5)
    assert not r["holes"][0]["far_side"] and not r["holes"][0]["through"]


@needs_cad
def test_every_hole_is_in_a_table(run: Any, tmp_path: Path) -> None:
    many = [[-90 + 36 * i, -50 + 20 * j] for i in range(6) for j in range(5)]
    r = run("cad.drawing", "drawing", part={"name": "grid", "material": "al6061-t6", "features": [
        {"op": "box", "x": 200, "y": 120, "z": 8},
        {"op": "hole", "diameter": 6, "points": many}]})  # fmt: skip
    text = _table(tmp_path)
    assert r["verified"], r["checks"]
    assert len(r["holes"]) == 30 and r["sheets"] == 2 and "holes on the next sheet" in text
    assert all(f">H{i}</text>" in text.partition("HOLES AND SLOTS")[2] for i in range(1, 31))


@needs_cad
def test_steps_and_outer_diameters_are_drawn(run: Any, tmp_path: Path) -> None:
    """A foot with a narrower post and a square column: all that a workshop has to know."""
    circle = {"kind": "circle", "radius": 60}
    r = run("cad.drawing", "drawing", part={"name": "post", "material": "al6061-t6", "features": [
        {"op": "extrude", "profile": circle, "distance": 10},
        {"op": "extrude", "profile": {"kind": "circle", "radius": 38}, "distance": 60},
        {"op": "extrude", "profile": {"kind": "rect", "width": 40, "height": 40},
         "distance": 100}]})  # fmt: skip
    assert r["steps_mm"]["z"] == [0, 10, 60, 100]
    assert r["steps_mm"]["x"] == [0, 22, 40, 80, 98, 120]
    assert [(o["diameter"], o["from"], o["to"]) for o in r["outer_mm"]] == [(120, 0, 10),
                                                                          (76, 10, 60)]  # fmt: skip
    svg = _table(tmp_path)
    assert "Outside: Ø120 (Z 0 to 10), Ø76 (Z 10 to 60)" in svg and ">50</text>" in svg


@needs_cad
def test_deep_pockets_and_hollow_blocks_cannot_be_milled(run: Any) -> None:
    box = {"op": "box", "x": 60, "y": 60, "z": 60}
    void = {"op": "extrude", "profile": {"kind": "circle", "radius": 10}, "distance": 5,
            "both": True, "mode": "cut"}  # fmt: skip
    part = {"name": "block", "material": "al6061-t6"}
    bad = run("cad.make", "make", part={**part, "features": [box, void]})
    assert not next(f for f in bad["findings"] if f["rule"] == "closed voids")["ok"]
    deep = {"op": "extrude", "profile": {"kind": "slot", "length": 30, "width": 4}, "distance": 40,
            "mode": "cut"}  # fmt: skip
    r = run("cad.make", "make", part={**part, "features": [box, deep]})
    reach = next(f for f in r["findings"] if f["rule"] == "cutter reach")
    assert not reach["ok"] and "7.5 cutter diameters" in reach["text"], reach


@needs_cad
def test_a_narrow_groove_and_a_hole_that_breaks_out(run: Any, tmp_path: Path) -> None:
    box = {"op": "box", "x": 60, "y": 40, "z": 30}
    groove = {"op": "extrude", "plane": "XY", "offset": -10, "distance": 30, "mode": "cut",
              "profile": {"kind": "rect", "width": 80, "height": 1}}  # fmt: skip
    part = {"name": "block", "material": "al6061-t6"}
    r = run("cad.make", "make", part={**part, "features": [box, groove]})
    slit = next(f for f in r["findings"] if f["rule"] == "narrow grooves")
    assert not slit["ok"] and "1.00 mm wide" in slit["text"], slit
    wide = {**groove, "profile": {"kind": "rect", "width": 80, "height": 8}}
    r = run("cad.make", "make", part={**part, "features": [box, wide]})
    assert next(f for f in r["findings"] if f["rule"] == "narrow grooves")["ok"]
    # 4 mm from the edge, so the hole is open at the side
    broken = {"op": "hole", "diameter": 10, "points": [[26, 5]]}
    d = run("cad.drawing", "drawing", part={**part, "features": [box, broken]})
    (row,) = d["holes"]
    assert (row["diameter"], row["x"], row["y"]) == pytest.approx((10, 56, 25))
    assert row["through"] and row["broken"] and d["verified"], d["checks"]
    assert "open side" in _table(tmp_path)
    edge = {"op": "hole", "diameter": 10, "points": [[30, 5]]}  # its middle on the edge itself
    d = run("cad.drawing", "drawing", part={**part, "features": [box, edge]})
    (row,) = d["holes"]
    assert (row["diameter"], row["x"], row["y"]) == pytest.approx((10, 60, 25)) and row["broken"]


@needs_cad
def test_problems_of_milling_are_found(run: Any) -> None:
    ok = run("cad.make", "make", part=PLATE)
    assert ok["can_be_made"] and ok["thinnest_wall_mm"] == pytest.approx(5)  # hole to edge
    many = run("cad.make", "make", part=PLATE, quantity=100)
    assert many["cost_usd"] < ok["cost_usd"] / 3  # the preparation is shared
    box = {"op": "box", "x": 40, "y": 40, "z": 20}
    pocket = {
        "op": "extrude",
        "profile": {"kind": "rect", "width": 39.4, "height": 30},
        "distance": 30,
        "both": True,
        "mode": "cut",
    }
    bad = run("cad.make", "make", part={**PLATE, "features": [box, pocket]})
    rules = {f["rule"]: f["ok"] for f in bad["findings"]}
    assert not bad["can_be_made"] and not rules["walls"] and not rules["sharp inner corners"]
    assert bad["thinnest_wall_mm"] == pytest.approx(0.3, abs=0.01)


@needs_cad
def test_overhang_in_printing(run: Any) -> None:
    bar = {"op": "box", "x": 5, "y": 20, "z": 30}
    up = run("cad.make", "make", process="printing",
             part={"name": "bar", "material": "pla", "features": [bar]})  # fmt: skip
    assert up["overhang_share"] == 0 and up["can_be_made"]
    ball = {"name": "ball", "material": "pla", "features": [{"op": "sphere", "radius": 10}]}
    r = run("cad.make", "make", process="printing", part=ball)
    # cap of a sphere steeper than 45 degrees: (1 - cos 45) / 2 of the surface
    assert r["overhang_share"] == pytest.approx((1 - math.cos(math.pi / 4)) / 2, abs=0.02)


@needs_cad
def test_a_hole_on_a_corner_of_the_plate_is_named(run: Any) -> None:
    plate = {"op": "box", "x": 60, "y": 40, "z": 10}
    hole = {"op": "hole", "diameter": 10, "points": [[30, 20]]}
    got = run("cad.drawing", "drawing", part={**PLATE, "features": [plate, hole]})
    assert any("cut by an edge, its middle at x 60, y 40, z 5" in q for q in got["not_drawn"])
    # a rounded pocket has inner radii too, but they are corners and no holes
    pocket = {"op": "extrude", "plane": "XY", "offset": 0, "distance": 10, "mode": "cut",
              "profile": {"kind": "rect", "width": 20, "height": 10}}  # fmt: skip
    round_ = {"op": "fillet", "radius": 3, "edges": "|Z"}
    got = run("cad.drawing", "drawing", part={**PLATE, "features": [plate, pocket, round_]})
    assert got["inner_radii_mm"] == [3] and not any("cut by" in q for q in got["not_drawn"])
