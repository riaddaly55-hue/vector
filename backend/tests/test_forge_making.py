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
