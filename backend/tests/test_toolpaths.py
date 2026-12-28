"""Slicing and milling: the finished machine code against solids known in advance."""

from __future__ import annotations

import importlib.util
import math
import shutil
from pathlib import Path
from typing import Any

import pytest

from vector.core.engines import read_intent

pytestmark = pytest.mark.skipif(
    any(importlib.util.find_spec(m) is None for m in ("cadquery", "shapely", "scipy")),
    reason="needs the forge group",
)
needs_slicer = pytest.mark.skipif(
    shutil.which("prusa-slicer") is None, reason="needs the package prusa-slicer"
)
BLOCK = [{"op": "box", "x": 40, "y": 30, "z": 20}]
POCKET = [*BLOCK, {"op": "hole", "diameter": 10, "points": [[0, 0]], "depth": 8}]


def _part(features: list[Any]) -> dict[str, Any]:
    return {"name": "piece", "material": "al6061-t6", "features": features}


def _run(kind: str, folder: Path, monkeypatch: Any, features: list[Any], **more: Any) -> Any:
    import subprocess

    from vector.forge.catalog import OPERATIONS, JobContext

    def solver(name: str, args: list[str], timeout: float, stdin: str | None = None) -> str:
        done = subprocess.run(  # noqa: S603 - a fixed name
            [name, *args], capture_output=True, text=True, timeout=timeout
        )
        assert done.returncode == 0, done.stderr[-500:]
        return done.stdout

    monkeypatch.chdir(folder)
    ctx = JobContext(".", 100, solver)
    got = OPERATIONS[f"cad.{kind}"].run({kind: {"part": _part(features), **more}}, ctx)
    return {**got, "kept": ctx.outputs}


@needs_slicer
def test_sliced_layers_are_the_sections_of_the_solid(tmp_path: Path, monkeypatch: Any) -> None:
    got = _run("slice", tmp_path, monkeypatch, POCKET)
    assert got["verified"] and got["layers"] == 100
    low, high = got["compared"][0], got["compared"][-1]
    assert low["sliced_mm2"] == pytest.approx(1200, rel=2e-3)
    assert high["sliced_mm2"] == pytest.approx(1200 - math.pi * 25, rel=3e-3)


@needs_slicer
def test_a_solid_print_pushes_out_the_volume_of_the_part(tmp_path: Path, monkeypatch: Any) -> None:
    got = _run("slice", tmp_path, monkeypatch, BLOCK, infill=1.0)
    assert got["share_filled"] == pytest.approx(1, abs=0.03)
    assert got["grams"] == pytest.approx(24 * 1.24, rel=0.03)


@needs_slicer
def test_an_overhang_fails_without_supports_and_needs_more_with(
    tmp_path: Path, monkeypatch: Any
) -> None:
    tee = [{"op": "box", "x": 10, "y": 10, "z": 20},
           {"op": "extrude", "distance": 5, "offset": 5,
            "profile": {"kind": "rect", "width": 40, "height": 10}}]  # fmt: skip
    bare = _run("slice", tmp_path, monkeypatch, tee)
    held = _run("slice", tmp_path, monkeypatch, tee, supports=True)
    assert [c["name"] for c in bare["checks"] if c["status"] != "passed"] == ["overhangs"]
    assert bare["compared"][-1]["solid_mm2"] == pytest.approx(400)
    assert held["cm3"]["support"] > 0.1 and held["verified"]
    turned = _run("slice", tmp_path, monkeypatch, tee, up="-z")
    assert turned["size_mm"] == pytest.approx(bare["size_mm"])


def test_milled_paths_leave_the_part(tmp_path: Path, monkeypatch: Any) -> None:
    got = _run("mill", tmp_path, monkeypatch, POCKET)
    assert got["verified"], got["checks"]
    assert got["left_mm3"] < 5 and got["too_deep_mm"] <= 0.03
    assert got["cutting_speed_m_min"] == pytest.approx(220)
    text = (tmp_path / "part.nc").read_text()
    assert "G21 G90" in text and text.rstrip().endswith("M30")
    assert (
        "-21.200" in text and "Z-21.3" not in text
    )  # 1 mm facing, 20 mm part, 0.2 mm into the board


def test_the_simulation_finds_a_cut_too_deep_and_a_rapid_through_material(
    tmp_path: Path, monkeypatch: Any
) -> None:
    import numpy as np

    from vector.forge.ops import toolpaths

    # a flat square plate 20 × 20, top at -1, bottom at -6
    a, b, c, d = ([-10, -10, -1], [10, -10, -1], [10, 10, -1], [-10, 10, -1])
    tri = np.array([[a, b, c], [a, c, d]], float)
    block = [-15.0, -15.0, 15.0, 15.0]

    def sim(depth: float, head: str = "G1") -> dict[str, Any]:
        rows = [("G0", -12, y, 5.0, 0, 0, "T1") for y in (-12,)]
        for i, y in enumerate(range(-12, 13, 2)):
            ends = (-12, 12) if i % 2 == 0 else (12, -12)
            rows += [(head, x, y, depth, 0, 600, "T1") for x in ends]
        return toolpaths.simulate(rows, {"T1": 4.0}, tri, block, -6.0)

    good, deep, thin = sim(-1.0), sim(-1.5), sim(-0.6)
    assert abs(good["too_deep_mm"]) < 1e-9 and good["left_mm3"] == 0
    assert deep["too_deep_mm"] == pytest.approx(0.5)
    assert thin["left_mm"] == pytest.approx(0.4)
    assert thin["left_mm3"] == pytest.approx(0.4 * 400, rel=0.05)
    assert sim(-1.0, "G0")["rapid_hits"] > 0


def test_what_a_cutter_cannot_do_is_said(tmp_path: Path, monkeypatch: Any) -> None:
    ball = _run("mill", tmp_path, monkeypatch, [{"op": "sphere", "radius": 12}])
    failed = {c["name"] for c in ball["checks"] if c["status"] != "passed"}
    assert failed == {"all_cut", "from_one_side"}
    # under the ball's equator: cylinder minus half ball
    r = 12
    note = next(c for c in ball["checks"] if c["name"] == "from_one_side")["detail"]
    assert float(note.split()[0]) == pytest.approx(math.pi * r**3 * (1 - 2 / 3), rel=0.03)


def test_small_holes_are_drilled(tmp_path: Path, monkeypatch: Any) -> None:
    holes = [*BLOCK, {"op": "hole", "diameter": 5, "points": [[-14, -9], [14, 9]]},
             {"op": "hole", "diameter": 3, "points": [[10, 0]], "depth": 6}]  # fmt: skip
    got = _run("mill", tmp_path, monkeypatch, holes)
    assert got["holes_drilled"] == 3 and len(got["tools"]) == 3 and got["verified"], got["checks"]
    without = _run("mill", tmp_path, monkeypatch, holes, drill=False)
    assert len(without["holes_too_narrow"]) == 3 and without["left_mm3"] > 600


@needs_slicer
def test_rest_slices_and_mills(client: Any, auth: Any) -> None:
    for tool, name in (("slice", "part.gcode"), ("mill", "part.nc")):
        r = client.post(f"/api/v1/forge/{tool}", json={"part": _part(BLOCK)}, headers=auth)
        out = r.json()["output"]
        assert r.status_code == 200 and out["verdict"] == "verified", r.text[:500]
        file = client.get(f"/api/v1/forge/artifacts/{out['data']['job']}/{name}", headers=auth)
        assert file.status_code == 200 and "G1" in file.text
    bad = client.post(
        "/api/v1/forge/slice", headers=auth,
        json={"part": _part([{"op": "box", "x": 400, "y": 30, "z": 20}])},
    ).json()  # fmt: skip
    assert "does not fit" in bad["output"]["text"]


def test_text_that_no_tool_needs_is_refused_at_once(client: Any, auth: Any) -> None:
    long = {"part": {"name": "a", "x": "1 " * 12_000}}
    assert client.post("/api/v1/forge/drawing", json=long, headers=auth).status_code == 413
    body = {"tool_id": "system.stop", "arguments": {"x": "1 " * 12_000}}
    assert client.post("/api/v1/tools/proposals", json=body, headers=auth).status_code == 413


@pytest.mark.parametrize(("text", "tool"), [
    ("Slice a 60 x 40 x 10 mm plate with four 5 mm holes in PETG", "forge.slice"),
    ("Tool paths for a 60 x 40 x 10 mm aluminium plate with a 16 mm hole", "forge.mill"),
    ("اطبع لوح 60 × 40 × 10 مم مع ثقب 5 مم", "forge.slice"),
    ("اطبع لوحة 60 × 40 × 10 مم مع أربعة ثقوب 5 مم", "forge.slice"),
    ("شرائح للطباعة ثلاثية الأبعاد لقطعة ٦٠ × ٤٠ × ١٠ مم", "forge.slice"),
    ("مسارات الأداة للوح 60 × 40 × 10 مم", "forge.mill"),
    ("slice a 60 x 40 x 10 mm rifle receiver", None),
    ("slice 60x40x10 mm bread", None),
    ("print a 60 x 40 x 10 mm steel plate", None),
    ("what is milling?", None),
])  # fmt: skip
def test_chat_starts_only_what_is_meant(text: str, tool: str | None) -> None:
    got = read_intent(text)
    assert (got.tool_id if got else None) == tool
    if got and "أربعة" in text:
        assert len(got.arguments["part"]["features"][1]["points"]) == 4
    if got and "four" in text:
        assert got.arguments["plastic"] == "PETG"
        assert len(got.arguments["part"]["features"][1]["points"]) == 4


def test_a_path_that_would_ruin_the_part_is_not_kept(tmp_path: Path, monkeypatch: Any) -> None:
    ball = [{"op": "sphere", "radius": 12}]
    got = _run("mill", tmp_path, monkeypatch, ball)
    assert not got["verified"]
    assert "(NOT VERIFIED: " in (tmp_path / "part.nc").read_text()
    from vector.forge.ops import toolpaths

    monkeypatch.setattr(toolpaths, "simulate", _too_deep(toolpaths.simulate))
    assert "part.nc" not in _run("mill", tmp_path, monkeypatch, BLOCK)["kept"]


def _too_deep(real: Any) -> Any:
    return lambda *a, **k: {**real(*a, **k), "too_deep_mm": 1.0}


def test_names_with_underscores_meet_the_boundary_too(client: Any, auth: Any) -> None:
    for name, code in (("build_a_rifle", 422), ("mounting_plate", None)):
        r = client.post("/api/v1/forge/materials", json={"material": name}, headers=auth)
        assert (r.status_code == 422) == (code == 422), r.text
    many = {"part": {"name": "a", "features": [""] * 3000}}
    assert client.post("/api/v1/forge/slice", json=many, headers=auth).status_code in (413, 422)


def _cut(*size: float, **slot: Any) -> list[dict[str, Any]]:
    box = {"op": "box", "x": size[0], "y": size[1], "z": size[2]}
    return [box, {"op": "extrude", "plane": "XY", "offset": size[2] / 2 - slot.pop("deep"),
                  "profile": slot, "distance": size[2], "mode": "cut"}]  # fmt: skip


@pytest.mark.parametrize(
    ("part", "more"),
    [
        (_cut(60, 40, 12, deep=3, kind="rect", width=30, height=4), {}),
        (_cut(100, 80, 12, deep=8, kind="rect", width=20, height=5.5), {}),
        ([{"op": "box", "x": 100, "y": 80, "z": 12},
          {"op": "hole", "diameter": 4, "points": [[-20, 0], [0, 0], [20, 0]]}], {"drill": False}),
        # smaller than the round corner of the cutter, but nothing of them was cut
        (_cut(60, 40, 12, deep=6, kind="rect", width=1.5, height=5), {}),
        (_cut(60, 40, 12, deep=12, kind="rect", width=1.5, height=5), {}),
        (_cut(60, 40, 12, deep=4, kind="rect", width=2, height=2), {}),
        (_cut(60, 40, 12, deep=6, kind="slot", length=8, width=4), {"tool_mm": 16}),
        (_cut(100, 80, 12, deep=6, kind="rect", width=5, height=5), {"tool_mm": 25}),
        ([{"op": "box", "x": 60, "y": 40, "z": 12},
          {"op": "hole", "diameter": 1.5, "points": [[0, 0]]}], {"drill": False}),
        (_cut(60, 40, 12, deep=0.25, kind="rect", width=40, height=4), {}),
        # a narrow notch in the wall of a pocket that was cut
        ([*_cut(60, 40, 12, deep=5, kind="rect", width=24, height=16),
          _cut(60, 40, 12, deep=5, kind="rect", width=30, height=1.5)[1]], {}),
        # open at the edge of the plate, half and right through
        (_cut(60, 40, 12, deep=12, kind="rect", width=4, height=30, center=[10, 20]), {}),
        (_cut(60, 40, 12, deep=6, kind="rect", width=4, height=30, center=[10, 20]), {}),
        (_cut(60, 40, 12, deep=12, kind="rect", width=5.5, height=60, center=[10, 20]), {}),
        (_cut(60, 40, 12, deep=12, kind="rect", width=8, height=6, center=[10, 20]),
         {"tool_mm": 16}),
        # keyways in a bore that was cut; the key would not fit
        *(([*_cut(60, 40, 12, deep=12, kind="rect", width=w, height=h, center=[0, h / 2]),
            {"op": "hole", "diameter": d, "points": [[0, 0]]}], {"tool_mm": t})
          for d, w, h, t in ((12, 4, 7.8, 6), (16, 5, 10.3, 6), (30, 8, 18.3, 12))),
        # thinner than the grid of the simulation
        (_cut(60, 40, 12, deep=5, kind="rect", width=0.5, height=20), {}),
        (_cut(60, 40, 12, deep=5, kind="rect", width=0.1, height=20), {}),
    ],
    ids=["slot", "pocket", "holes", "small slot", "through slot", "small pocket", "keyway",
         "square", "pin hole", "engraving", "notch", "open slot", "open half", "open 5.5",
         "edge notch", "keyway 12", "keyway 16", "keyway 30", "groove 0.5", "groove 0.1"],
)  # fmt: skip
def test_a_feature_that_was_not_cut_is_said(
    tmp_path: Path, monkeypatch: Any, part: Any, more: Any
) -> None:
    got = _run("mill", tmp_path, monkeypatch, part, **more)
    said = next(c for c in got["checks"] if c["name"] == "all_cut")
    assert said["status"] == "failed" and not got["verified"], said
    assert "NOT VERIFIED" in next(tmp_path.rglob("part.nc")).read_text()


def test_round_corners_are_measured_by_hand(tmp_path: Path, monkeypatch: Any) -> None:
    got = _run("mill", tmp_path, monkeypatch,
               _cut(80, 60, 12, deep=5, kind="rect", width=40, height=30))  # fmt: skip
    assert got["verified"], got["checks"]
    assert got["left_mm3"] == pytest.approx(4 * (9 - 2.25 * math.pi) * 5, rel=0.25)


@pytest.mark.parametrize("tool", [3, 12, 25])
def test_corners_alone_pass_with_every_cutter(tmp_path: Path, monkeypatch: Any, tool: int) -> None:
    got = _run("mill", tmp_path, monkeypatch,
               _cut(100, 80, 12, deep=5, kind="rect", width=60, height=40), tool_mm=tool)  # fmt: skip
    said = next(c for c in got["checks"] if c["name"] == "all_cut")
    assert said["status"] == "passed", said
    by_hand = 4 * (1 - math.pi / 4) * (tool / 2) ** 2 * 5
    assert got["left_mm3"] == pytest.approx(by_hand, rel=0.25, abs=6)  # the grid is 0.3 mm


@pytest.mark.parametrize("n", [3, 5, 6, 8])
def test_pockets_with_any_corner_pass(tmp_path: Path, monkeypatch: Any, n: int) -> None:
    pts = [[20 * math.cos(2 * math.pi * i / n), 20 * math.sin(2 * math.pi * i / n)]
           for i in range(n)]  # fmt: skip
    got = _run("mill", tmp_path, monkeypatch,
               _cut(80, 60, 12, deep=5, kind="polyline", points=pts))  # fmt: skip
    assert got["verified"], got["checks"]
    half = math.pi * (n - 2) / n / 2
    by_hand = n * (9 / math.tan(half) - 9 * (math.pi / 2 - half)) * 5
    assert got["left_mm3"] == pytest.approx(by_hand, rel=0.25, abs=6)


def test_what_the_cutter_fits_in_must_be_in_the_file(tmp_path: Path, monkeypatch: Any) -> None:
    from vector.forge.ops import toolpaths

    real = toolpaths._cut_level
    monkeypatch.setattr(toolpaths, "_cut_level",
                        lambda code, room, *a: real(code, room.buffer(-1.5), *a))  # fmt: skip
    got = _run("mill", tmp_path, monkeypatch,
               _cut(80, 60, 12, deep=5, kind="rect", width=40, height=30))  # fmt: skip
    assert next(c for c in got["checks"] if c["name"] == "all_cut")["status"] == "failed"


def test_a_cutter_does_not_reach_any_depth(tmp_path: Path, monkeypatch: Any) -> None:
    block = [{"op": "box", "x": 30, "y": 30, "z": 40}]
    got = _run("mill", tmp_path, monkeypatch, block, tool_mm=3)
    said = next(c for c in got["checks"] if c["name"] == "tool_reach")
    assert said["status"] == "failed" and "diameters" in said["detail"]


def _plate(points: list[tuple[float, float]], z: float) -> list[Any]:
    shape = {"kind": "polyline", "points": [list(p) for p in points]}
    return [{"op": "extrude", "plane": "XY", "distance": z, "profile": shape}]


def _open_slot(width: float) -> list[Any]:
    w = width / 2
    return [{"op": "box", "x": 100, "y": 60, "z": 10},
            {"op": "extrude", "mode": "cut", "plane": "XY", "offset": 5, "distance": -10,
             "profile": {"kind": "polyline",
                         "points": [[20, -w], [55, -w], [55, w], [20, w]]}}]  # fmt: skip


STAR = [((40 if i % 2 == 0 else 22) * math.cos(math.pi * i / 5),
         (40 if i % 2 == 0 else 22) * math.sin(math.pi * i / 5)) for i in range(10)]  # fmt: skip


@pytest.mark.parametrize(
    ("points", "tool"),
    [
        ([(0, 0), (80, 0), (80, 30), (30, 30), (30, 70), (0, 70)], 6),
        ([(0, 0), (80, 0), (80, 30), (30, 30), (30, 70), (0, 70)], 20),
        ([(0, 0), (30, 0), (30, 10), (10, 10), (10, 30), (0, 30)], 6),
        ([(-40, 0), (40, 0), (40, 20), (10, 20), (10, 70), (-10, 70), (-10, 20), (-40, 20)], 6),
        (STAR, 6),
    ],
    ids=["L", "L-20mm", "small-L", "T", "star"],
)
def test_outlines_with_hollows_are_milled(
    tmp_path: Path, monkeypatch: Any, points: list[tuple[float, float]], tool: float
) -> None:
    got = _run("mill", tmp_path, monkeypatch, _plate(points, 8), tool_mm=tool)
    assert got["verified"], got["checks"]


def test_no_bridge_stands_in_an_open_slot(tmp_path: Path, monkeypatch: Any) -> None:
    got = _run("mill", tmp_path, monkeypatch, _open_slot(10))
    assert got["verified"], got["checks"]
    assert any("4 bridges, 1.5 mm high" in a for a in got["assumed"])
    assert got["tabs_mm3"] == pytest.approx(4 * 3 * 1.5 * 6)  # to one cutter beside the part
    # above the bridges the path goes all the way round, below them it goes over them
    text = (tmp_path / "part.nc").read_text()
    assert "Z-9.500" in text and "Z-11.200" in text  # 1 mm facing
    # a slot the cutter does not fit in is named, whatever holds the part
    got = _run("mill", tmp_path, monkeypatch, _open_slot(5))
    said = next(c for c in got["checks"] if c["name"] == "all_cut")
    assert said["status"] == "failed" and "too narrow for this cutter" in said["detail"]


@pytest.mark.parametrize(
    ("width", "deep", "tool", "passes"),
    [(12, 3.4, 25, False), (3, 1, 16, False), (2.8, 2.4, 6, False), (3, 2.55, 6, False),
     (4, 2, 6, False), (30, 10, 6, True), (40, 20, 6, True)],
)  # fmt: skip
def test_a_notch_too_small_for_the_cutter_is_no_corner(
    tmp_path: Path, monkeypatch: Any, width: float, deep: float, tool: float, passes: bool
) -> None:
    notch = [[-width / 2, 30], [0, 30 - deep], [width / 2, 30]]
    got = _run("mill", tmp_path, monkeypatch, [
        {"op": "box", "x": 100, "y": 60, "z": 6},
        {"op": "extrude", "mode": "cut", "plane": "XY", "offset": 3, "distance": -6,
         "profile": {"kind": "polyline", "points": notch}},
    ], tool_mm=tool)  # fmt: skip
    assert got["verified"] is passes, got["checks"]


@pytest.mark.parametrize("deep", [0.79375, 4.7625, 2.66667, 5.55555])
def test_depths_with_many_decimals_are_cut(tmp_path: Path, monkeypatch: Any, deep: float) -> None:
    got = _run("mill", tmp_path, monkeypatch,
               _cut(80, 60, 12, deep=deep, kind="rect", width=30, height=20))  # fmt: skip
    assert got["verified"], got["checks"]


_BOX = {"op": "box", "x": 100, "y": 80, "z": 12}


def _side(d: float, deep: float) -> dict[str, Any]:
    return {"op": "extrude", "plane": "XZ", "offset": 40 - deep, "distance": deep + 5,
            "mode": "cut", "profile": {"kind": "circle", "radius": d / 2}}  # fmt: skip


@pytest.mark.parametrize(
    ("size", "cut", "mm3"),
    [
        ((100, 80, 12), {"kind": "rect", "width": 16, "height": 12, "deep": 2}, 384),
        ((100, 80, 12), {"kind": "circle", "radius": 6, "deep": 4}, 452),
        ((100, 80, 12), {"kind": "rect", "width": 3, "height": 100, "deep": 1}, 240),
        ((200, 150, 20), {"kind": "rect", "width": 50, "height": 20, "deep": 3}, 3000),
    ],
    ids=["pocket", "counterbore", "groove", "large plate"],
)
def test_what_lies_underneath_needs_another_clamping(
    tmp_path: Path, monkeypatch: Any, size: Any, cut: Any, mm3: float
) -> None:
    deep = cut.pop("deep")
    got = _run("mill", tmp_path, monkeypatch, [
        {"op": "box", "x": size[0], "y": size[1], "z": size[2]},
        {"op": "extrude", "plane": "XY", "offset": -size[2] / 2 - 5, "distance": 5 + deep,
         "mode": "cut", "profile": cut},
    ])  # fmt: skip
    said = next(c for c in got["checks"] if c["name"] == "from_one_side")
    assert said["status"] == "failed" and not got["verified"]
    assert float(said["detail"].split()[0]) == pytest.approx(mm3, rel=0.02)
    assert f"{deep} mm above the underside" in said["detail"]


@pytest.mark.parametrize("d", [3, 5])
def test_a_hole_from_the_side_needs_another_clamping(d: float) -> None:
    pytest.importorskip("cadquery")
    from vector.forge.cad_spec import PartSpec
    from vector.forge.catalog import OPERATIONS  # noqa: F401 - loads the operations
    from vector.forge.ops.cad import bbox, build_part
    from vector.forge.ops.toolpaths import _underneath, meshed

    _, solid = build_part(PartSpec.model_validate(_part([_BOX, _side(d, 20)])))
    tri, lean = meshed(solid)
    (hole,), _ = _underneath(tri, lean, bbox(solid)[0][2])
    assert hole["mm3"] == pytest.approx(math.pi * d**2 / 4 * 20, rel=0.03)
    assert abs(hole["x"]) < 1 and hole["z"] == pytest.approx(6 + d / 2, abs=0.1)


@pytest.mark.parametrize("d", [59, 60, 61])
def test_discs_are_milled_with_their_bridges(tmp_path: Path, monkeypatch: Any, d: float) -> None:
    got = _run("mill", tmp_path, monkeypatch, [{"op": "cylinder", "radius": d / 2, "height": 8}])
    assert got["verified"], got["checks"]
    assert any("4 bridges" in a for a in got["assumed"])


def test_a_part_that_can_turn_is_said(tmp_path: Path, monkeypatch: Any) -> None:
    got = _run("mill", tmp_path, monkeypatch, _plate(STAR, 8))
    assert any("no holding bridges" in a for a in got["assumed"])
    assert "(no holding bridges" in (tmp_path / "part.nc").read_text()


def _edged(x: float, y: float, op: str, size: float) -> list[Any]:
    key = "length" if op == "chamfer" else "radius"
    return [{"op": "box", "x": x, "y": y, "z": 12}, {"op": op, key: size, "edges": ">Z"}]


@pytest.mark.parametrize("plate", [(60, 40), (150, 100), (300, 200)])
@pytest.mark.parametrize(
    ("op", "size", "good"),
    [("chamfer", 0.3, True), ("chamfer", 0.5, False), ("chamfer", 2, False),
     ("fillet", 0.5, True), ("fillet", 1, False)],
)  # fmt: skip
def test_a_broken_edge_is_judged_the_same_on_every_plate(
    tmp_path: Path, monkeypatch: Any, plate: tuple[int, int], op: str, size: float, good: bool
) -> None:
    got = _run("mill", tmp_path, monkeypatch, _edged(*plate, op, size))
    assert got["verified"] is good
    x, y = plate
    # nothing of the edge was cut: all of it is left
    across = size**2 / 2 if op == "chamfer" else size**2 * (1 - math.pi / 4)
    assert got["left_mm3"] == pytest.approx(across * 2 * (x + y), rel=0.05)


def _cone(wide: float, narrow: float, high: float) -> list[Any]:
    points = [[0, 0], [wide / 2, 0], [narrow / 2, high], [0, high]]
    return [{"op": "revolve", "profile": {"kind": "polyline", "points": points}}]


@pytest.mark.parametrize(
    ("wide", "narrow", "high"), [(60, 59.8, 20), (40, 39.6, 20), (60, 59.6, 12)]
)
@pytest.mark.parametrize("tabs", [True, False])
def test_a_slightly_tapered_part_is_no_overhang(
    tmp_path: Path, monkeypatch: Any, wide: float, narrow: float, high: float, tabs: bool
) -> None:
    got = _run("mill", tmp_path, monkeypatch, _cone(wide, narrow, high), tabs=tabs)
    assert got["verified"], [c for c in got["checks"] if c["status"] != "passed"]


@pytest.mark.parametrize("sizes", [(40, 30, 10), (200, 194, 20)])
def test_a_steep_cone_is_left_in_steps_but_never_cut_into(
    tmp_path: Path, monkeypatch: Any, sizes: tuple[float, float, float]
) -> None:
    got = _run("mill", tmp_path, monkeypatch, _cone(*sizes))
    bad = [c["name"] for c in got["checks"] if c["status"] != "passed"]
    assert bad == ["all_cut"]  # steps, and no other place


def test_a_wall_that_leans_outwards_is_an_overhang(tmp_path: Path, monkeypatch: Any) -> None:
    got = _run("mill", tmp_path, monkeypatch, _cone(59.8, 60, 20))
    assert "from_one_side" in [c["name"] for c in got["checks"] if c["status"] != "passed"]


@pytest.mark.parametrize(("size", "good"), [(0.2, True), (1, False)])
def test_a_small_edge_underneath_is_deburred_by_hand(
    tmp_path: Path, monkeypatch: Any, size: float, good: bool
) -> None:
    part = _edged(60, 40, "chamfer", size)
    part[1]["edges"] = "<Z"
    got = _run("mill", tmp_path, monkeypatch, part)
    assert got["verified"] is good and any("deburr" in a for a in got["assumed"]) is good


def _recess(deep: float, *profiles: dict[str, Any]) -> list[Any]:
    """Cut into the underside of a plate 12 mm thick."""
    cuts = [{"op": "extrude", "plane": "XY", "offset": -11, "distance": 5 + deep, "mode": "cut",
             "profile": p} for p in profiles]  # fmt: skip
    return [{"op": "box", "x": 100, "y": 80, "z": 12}, *cuts]


@pytest.mark.parametrize(
    ("part", "mm3"),
    [
        (_recess(0.25, {"kind": "rect", "width": 50, "height": 30}), 375),
        (_recess(0.29, {"kind": "rect", "width": 50, "height": 30}), 435),
        (_recess(0.28, {"kind": "circle", "radius": 20}), 352),
        (_recess(0.25, {"kind": "rect", "width": 5, "height": 90}), 100),
        (_recess(0.25, {"kind": "rect", "width": 0.25, "height": 90}), 5),
        (_recess(0.2, *({"kind": "rect", "width": 2, "height": 2, "center": [x, y]}
                        for x in (-30, -10, 10, 30) for y in (-20, 0, 20))), 10),
    ],
    ids=["pocket 0.25", "pocket 0.29", "round", "groove", "fine groove", "marks"],
)  # fmt: skip
def test_a_shallow_recess_underneath_is_no_edge_to_deburr(
    tmp_path: Path, monkeypatch: Any, part: Any, mm3: float
) -> None:
    got = _run("mill", tmp_path, monkeypatch, part)
    said = next(c for c in got["checks"] if c["name"] == "from_one_side")
    assert said["status"] == "failed" and not got["verified"]
    assert float(said["detail"].split()[0]) == pytest.approx(mm3, rel=0.02)
    assert not any("deburr" in a for a in got["assumed"])


@pytest.mark.parametrize(
    ("ends", "middle"), [(60, 58.4), (58.4, 60)], ids=["hourglass", "crowned roller"]
)
def test_a_wall_that_leans_in_and_out_again_is_an_overhang(
    tmp_path: Path, monkeypatch: Any, ends: float, middle: float
) -> None:
    points = [[0, 0], [ends / 2, 0], [middle / 2, 15], [ends / 2, 30], [0, 30]]
    got = _run("mill", tmp_path, monkeypatch,
               [{"op": "revolve", "profile": {"kind": "polyline", "points": points}}],
               tool_mm=8)  # fmt: skip
    bad = {c["name"]: c["detail"] for c in got["checks"] if c["status"] != "passed"}
    assert set(bad) == {"from_one_side"}  # its steps stand out 0.21 mm: allowed
    # the ring between the widest cylinder and the wall
    a, b = ends / 2, middle / 2
    frustum = math.pi * 15 / 3 * (a * a + a * b + b * b)
    ring = math.pi * max(a, b) ** 2 * 15 - frustum
    exact = ring * (2 if ends > middle else 1)  # the waist goes down to the lower half
    assert float(bad["from_one_side"].split()[0]) == pytest.approx(exact, rel=0.03)


@pytest.mark.parametrize(
    ("cone", "down", "tool"),
    [((40, 30, 10), 0.25, 6), ((40, 30, 20), 0.25, 6), ((25, 21, 8), 0.3, 3),
     ((35, 33, 12), 0.5, 4)],
)  # fmt: skip
def test_a_cone_in_fine_levels_passes_with_its_bridges(
    tmp_path: Path, monkeypatch: Any, cone: tuple[float, float, float], down: float, tool: float
) -> None:
    got = _run("mill", tmp_path, monkeypatch, _cone(*cone), step_down_mm=down, tool_mm=tool)
    assert got["verified"], [c for c in got["checks"] if c["status"] != "passed"]


@pytest.mark.parametrize(
    "part",
    [
        [{"op": "box", "x": 90, "y": 60, "z": 12}, {"op": "fillet", "radius": 6, "edges": "|Z"}],
        [{"op": "cylinder", "radius": 30, "height": 12}],
    ],
    ids=["rounded plate", "disc"],
)
def test_a_round_outline_is_held_by_its_bridges(
    tmp_path: Path, monkeypatch: Any, part: Any
) -> None:
    got = _run("mill", tmp_path, monkeypatch, part)
    assert got["verified"] and not any("not opposite" in a for a in got["assumed"])


def test_a_countersunk_hole_keeps_its_file(tmp_path: Path, monkeypatch: Any) -> None:
    sink = {"kind": "polyline", "points": [[0, 1], [5, 6], [0, 6]]}
    got = _run("mill", tmp_path, monkeypatch, [
        {"op": "box", "x": 60, "y": 40, "z": 12},
        {"op": "hole", "diameter": 5, "points": [[0, 0]]},
        {"op": "revolve", "mode": "cut", "profile": sink},
    ])  # fmt: skip
    # the cone stays in steps, but the drill does not run fast into what lies there
    assert [c["name"] for c in got["checks"] if c["status"] != "passed"] == ["all_cut"]
    assert "part.nc" in got["kept"]


@pytest.mark.parametrize(("angle", "good"), [(50, False), (57, True)])
def test_a_corner_too_sharp_is_named(
    tmp_path: Path, monkeypatch: Any, angle: float, good: bool
) -> None:
    half = 30 * math.tan(math.radians(angle) / 2)
    wedge = {"kind": "polyline", "points": [[-15, 0], [15, half], [15, -half]]}
    got = _run("mill", tmp_path, monkeypatch, [
        {"op": "box", "x": 100, "y": 80, "z": 12},
        {"op": "extrude", "plane": "XY", "offset": 0, "distance": 12, "mode": "cut",
         "profile": wedge},
    ])  # fmt: skip
    assert got["verified"] is good
    said = next(c["detail"] for c in got["checks"] if c["name"] == "all_cut")
    assert ("corner sharper than 55°" in said) is not good


def _drilled(size: tuple[float, float, float], nx: int, ny: int, d: float) -> list[dict[str, Any]]:
    x, y, z = size
    spots = [[(i - (nx - 1) / 2) * x / (nx + 0.3), (j - (ny - 1) / 2) * y / (ny + 0.3)]
             for i in range(nx) for j in range(ny)]  # fmt: skip
    return [{"op": "box", "x": x, "y": y, "z": z}, {"op": "hole", "diameter": d, "points": spots}]


@pytest.mark.parametrize(
    ("size", "nx", "ny", "d"), [((100, 80, 8), 8, 5, 5), ((200, 120, 8), 12, 10, 6)]
)
def test_plates_with_many_holes_are_milled(
    tmp_path: Path, monkeypatch: Any, size: Any, nx: int, ny: int, d: float
) -> None:
    got = _run("mill", tmp_path, monkeypatch, _drilled(size, nx, ny, d))
    assert got["verified"] and got["holes_drilled"] == nx * ny
    assert any("bridges, 1.5 mm high" in a for a in got["assumed"])


@pytest.mark.parametrize("radius", [5, 40, 90])
def test_the_mesh_is_as_close_to_a_ball_as_it_says(radius: float) -> None:
    np = pytest.importorskip("numpy")
    cq = pytest.importorskip("cadquery")
    from vector.forge.catalog import OPERATIONS  # noqa: F401 - loads the operations
    from vector.forge.ops.toolpaths import TOL, meshed

    tri, lean = meshed(cq.Workplane().sphere(radius).val())
    middle = tri.mean(axis=1)
    off = radius - np.linalg.norm(middle, axis=1)
    assert off.min() > -1e-6 and off.max() < 2.5 * TOL
    # the slope of the surface over the middle of each triangle
    assert np.abs(lean - middle[:, 2] / np.linalg.norm(middle, axis=1)).max() < 0.02


def test_a_rounded_plate_with_holes_says_where_steps_stay(tmp_path: Path, monkeypatch: Any) -> None:
    box, holes = _drilled((150, 100, 20), 4, 3, 6)
    got = _run("mill", tmp_path, monkeypatch, [
        box, {"op": "fillet", "radius": 10, "edges": "|Z"},
        {"op": "fillet", "radius": 3, "edges": ">Z"}, holes,
    ])  # fmt: skip
    assert [c["name"] for c in got["checks"] if c["status"] == "failed"] == ["all_cut"]
    assert "slope or a rounded edge" in got["missed"][0]["why"] and got["holes_drilled"] == 12


@pytest.mark.parametrize(("width", "high"), [(1, "0.8"), (2, "0.6"), (2.9, "0.6"), (6, "0.6")])
def test_bridges_do_not_lie_on_a_thin_flange(
    tmp_path: Path, monkeypatch: Any, width: float, high: str
) -> None:
    got = _run("mill", tmp_path, monkeypatch, [
        {"op": "box", "x": 60, "y": 40, "z": 0.8},
        {"op": "extrude", "plane": "XY", "offset": 0.3, "distance": 10.1, "mode": "add",
         "profile": {"kind": "rect", "width": 60 - 2 * width, "height": 40 - 2 * width}},
    ])  # fmt: skip
    assert got["verified"] and any(f"bridges, {high} mm high" in a for a in got["assumed"])


def test_an_outline_of_many_short_sides_is_milled(tmp_path: Path, monkeypatch: Any) -> None:
    pts = []
    for k in range(360):
        a = math.radians(k)
        r = 30 + 3 * math.cos(3 * a)
        pts.append([r * math.cos(a), r * math.sin(a)])
    lobes = {"op": "extrude", "plane": "XY", "offset": 0, "distance": 10,
             "profile": {"kind": "polyline", "points": pts}}  # fmt: skip
    assert _run("mill", tmp_path, monkeypatch, [lobes], tool_mm=20)["verified"]


@pytest.mark.parametrize("chamfer", [True, False])
def test_drills_go_through_a_broken_edge_but_not_through_a_floor(
    tmp_path: Path, monkeypatch: Any, chamfer: bool
) -> None:
    more = (
        [{"op": "hole", "diameter": 5, "points": [[0, 0]]},
         {"op": "revolve", "mode": "cut", "profile": {"kind": "polyline", "points": [
             [0, -5], [2.75, -5], [2.5, -4.75], [0, -4.75]]}}]
        if chamfer else
        [{"op": "extrude", "plane": "XY", "offset": -4.75, "distance": 20, "mode": "cut",
          "profile": {"kind": "circle", "radius": 2.5}}]
    )  # fmt: skip
    got = _run("mill", tmp_path, monkeypatch, [{"op": "box", "x": 60, "y": 40, "z": 10}, *more])
    assert got["verified"] and got["holes_drilled"] == 1


def test_a_flat_cone_with_fine_levels(tmp_path: Path, monkeypatch: Any) -> None:
    cone = [{"op": "revolve", "profile": {
        "kind": "polyline", "points": [[0, 0], [25, 0], [5, 4], [0, 4]]}}]  # fmt: skip
    got = _run("mill", tmp_path, monkeypatch, cone, step_down_mm=0.2)
    assert got["verified"] and any("held from underneath" in a for a in got["assumed"])
    assert not _run("mill", tmp_path, monkeypatch, cone, step_down_mm=0.5)["verified"]


@pytest.mark.parametrize("ledge", [11.8, 12.3, 13.0])
def test_a_narrow_ledge_does_not_hide_the_steps_beside_it(
    tmp_path: Path, monkeypatch: Any, ledge: float
) -> None:
    points = [[0, 0], [40.2 + ledge, 0], [40.2, ledge], [40, ledge], [40, 20], [0, 20]]
    got = _run("mill", tmp_path, monkeypatch,
               [{"op": "revolve", "profile": {"kind": "polyline", "points": points}}],
               step_down_mm=3)  # fmt: skip
    bad = {c["name"] for c in got["checks"] if c["status"] != "passed"}
    assert bad == {"all_cut"}


def test_a_thin_lip_under_a_hole_is_no_broken_edge(tmp_path: Path, monkeypatch: Any) -> None:
    ops = [{"op": "box", "x": 40, "y": 30, "z": 8},
           {"op": "hole", "diameter": 2, "points": [[0, 0]]},
           {"op": "hole", "diameter": 5, "depth": 7.75, "points": [[0, 0]]}]  # fmt: skip
    got = _run("mill", tmp_path, monkeypatch, ops)
    deep = next(c for c in got["checks"] if c["name"] == "not_too_deep")
    assert deep["status"] == "passed", deep
