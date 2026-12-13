"""vector.perception: schema, relations, spatial levels, explanations and intents.

These tests use hand-written observations. They check the server-side logic only and are not
evidence that a camera works (that evidence is the browser e2e run in the Day 5 verification doc).
"""

from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import ValidationError

from vector.geometry import transform as tf
from vector.perception import explain as EX
from vector.perception import intent as IN
from vector.perception import relations as REL
from vector.perception import spatial as SP
from vector.perception.observation import Box, DetectedObject, Observation, Point2

NOW = datetime(2026, 12, 13, 10, 0, tzinfo=UTC)


def obj(
    i: str, label: str, x: float, y: float, w: float, h: float, s: float = 0.8
) -> dict[str, Any]:
    return {
        "id": i,
        "label": label,
        "score": s,
        "box": {"x": x, "y": y, "w": w, "h": h},
        "model": "efficientdet_lite0",
    }


def make(**kw: Any) -> Observation:
    base: dict[str, Any] = {"frame": {"width": 640, "height": 480, "captured_at": NOW.isoformat()}}
    base.update(kw)
    return Observation.model_validate(base)


DESK = make(
    objects=[
        obj("o1", "dining table", 0.05, 0.55, 0.9, 0.4, 0.71),
        obj("o2", "cup", 0.30, 0.45, 0.08, 0.14, 0.88),
        obj("o3", "laptop", 0.55, 0.30, 0.30, 0.30, 0.93),
        obj("o4", "person", 0.0, 0.0, 0.2, 0.5, 0.66),
    ],
    hands=[
        {
            "id": "h1",
            "handedness": "right",
            "handedness_score": 0.9,
            "presence_score": 0.95,
            "box": {"x": 0.7, "y": 0.6, "w": 0.15, "h": 0.25},
            "palm_center": {"x": 0.77, "y": 0.72},
            "fingers": {
                "thumb": "extended",
                "index": "extended",
                "middle": "extended",
                "ring": "extended",
                "pinky": "extended",
            },
            "gesture": "open_palm",
            "gesture_score": 0.91,
            "orientation": {"roll_deg": 5.0, "facing": "camera"},
        }
    ],
    text=[{"text": "Quarterly plan", "language": "en", "confidence": 0.87}],
)


# --- schema -------------------------------------------------------------------------------------


def test_schema_round_trip_and_summary() -> None:
    o = Observation.model_validate(DESK.model_dump(by_alias=True, mode="json"))
    assert o == DESK
    assert o.model_dump(by_alias=True)["schema"] == "perception.observation.v1"
    assert o.summary() == {
        "objects": 4,
        "hands": 1,
        "text_blocks": 1,
        "processing": "local_browser",
    }
    assert o.label_counts()["cup"] == 1


@pytest.mark.parametrize("field", ["image", "frame_data", "jpeg", "pixels"])
def test_schema_has_no_place_for_pixels(field: str) -> None:
    data = DESK.model_dump(by_alias=True, mode="json")
    data[field] = "data:image/jpeg;base64,AAAA"
    with pytest.raises(ValidationError):
        Observation.model_validate(data)
    data = DESK.model_dump(by_alias=True, mode="json")
    data["objects"][0][field] = "AAAA"
    with pytest.raises(ValidationError):
        Observation.model_validate(data)


def test_schema_bounds() -> None:
    with pytest.raises(ValidationError):
        Box(x=0.9, y=0.0, w=0.3, h=0.1)  # outside the frame
    with pytest.raises(ValidationError):
        make(objects=[obj(f"o{i}", "cup", 0.1, 0.1, 0.1, 0.1) for i in range(101)])
    with pytest.raises(ValidationError):
        make(objects=[obj("a", "cup", 0.1, 0.1, 0.1, 0.1), obj("a", "cup", 0.2, 0.1, 0.1, 0.1)])
    with pytest.raises(ValidationError):
        make(processing="cloud")
    with pytest.raises(ValidationError):
        make(hands=[DESK.hands[0].model_dump()] * 3)
    bad = DESK.hands[0].model_dump()
    bad["fingers"] = {"sixth": "extended"}
    with pytest.raises(ValidationError):
        make(hands=[bad])
    with pytest.raises(ValidationError):
        make(timings_ms={"x" * 41: 1.0})


# --- relations ----------------------------------------------------------------------------------


def rels(o: Observation) -> set[tuple[str, str, str, str]]:
    return {(r.subject, r.predicate, r.target, r.kind) for r in REL.relations(o.objects)}


def test_relations_image_plane_and_heuristic() -> None:
    r = rels(DESK)
    assert ("o2", "left_of", "o3", "image_plane") in r
    assert ("o2", "appears_on", "o1", "heuristic") in r
    assert ("o3", "appears_on", "o1", "heuristic") in r
    # a support never sits "on" the object it supports; a person is not placed "on" anything
    assert not any(s == "o1" and p == "appears_on" for s, p, _, _ in r)
    for x in REL.relations(DESK.objects):
        if x.kind == "heuristic":
            assert "depth" in x.basis and x.confidence < 0.6


def test_relation_geometry_helpers() -> None:
    a, b = Box(x=0.1, y=0.1, w=0.2, h=0.2), Box(x=0.15, y=0.15, w=0.05, h=0.05)
    assert REL.contained(b, a) == pytest.approx(1.0)
    assert REL.iou(a, a) == pytest.approx(1.0)
    assert REL.gap(a, Box(x=0.5, y=0.1, w=0.1, h=0.1)) == pytest.approx(0.2)
    o = [
        DetectedObject(id="a", label="cup", score=0.9, box=b, model="m"),
        DetectedObject(id="b", label="tv", score=0.9, box=a, model="m"),
    ]
    assert ("a", "inside_box_of", "b", "image_plane") in {
        (r.subject, r.predicate, r.target, r.kind) for r in REL.relations(o)
    }
    assert REL.layout(DESK.objects)["bottom-centre"] == ["o1"]


def test_relations_are_bounded() -> None:
    many = make(
        objects=[
            obj(f"o{i}", "cup", (i % 10) * 0.09, (i // 10) * 0.09, 0.05, 0.05) for i in range(100)
        ]
    )
    assert len(REL.relations(many.objects)) <= REL.MAX_OBJECTS * (REL.MAX_OBJECTS - 1) * 4


# --- spatial levels -----------------------------------------------------------------------------


def test_image_point_is_only_image_2d() -> None:
    p = SP.image_point(DESK.objects[1].box, confidence=0.88)
    d = p.as_dict()
    assert d["level"] == "image_2d" and d["is_measurement"] is False and d["sigma"] is None
    assert p.coords == pytest.approx((0.34, 0.52))


def test_ray_centre_and_mirroring() -> None:
    intr = SP.Intrinsics.assumed(640, 480)
    assert not intr.calibrated
    centre = SP.image_point(Point2(x=0.5, y=0.5), confidence=1.0)
    assert SP.ray(centre, intr) == pytest.approx((0.0, 0.0, 1.0))
    left = SP.image_point(Point2(x=0.25, y=0.5), confidence=1.0)
    assert SP.ray(left, intr)[0] < 0 < SP.ray(left, intr, mirrored=True)[0]
    # 65° horizontal field of view: the frame edge is 32.5° off axis
    edge = SP.ray(SP.image_point(Point2(x=1.0, y=0.5), confidence=1.0), intr)
    assert math.degrees(math.atan2(edge[0], edge[2])) == pytest.approx(32.5)


def test_lift_never_promotes_without_measurement_and_calibration() -> None:
    p = SP.image_point(Point2(x=0.75, y=0.5), confidence=0.9)
    assumed = SP.Intrinsics.assumed(640, 480)
    calibrated = SP.Intrinsics(500, 500, 320, 240, 640, 480, calibrated=True)
    est = SP.lift(p, assumed, SP.Depth(1.2, 0.4, "estimated"))
    assert est.level == "relative_3d" and est.confidence < 0.9
    assert any("not measured" in b for b in est.basis)
    meas_uncal = SP.lift(p, assumed, SP.Depth(1.2, 0.01, "measured"))
    assert meas_uncal.level == "relative_3d"
    assert any("intrinsics are not calibrated" in b for b in meas_uncal.basis)
    est_cal = SP.lift(p, calibrated, SP.Depth(1.2, 0.4, "assumed"))
    assert est_cal.level == "relative_3d"
    metric = SP.lift(p, calibrated, SP.Depth(1.2, 0.01, "measured"))
    assert metric.level == "metric_3d" and metric.as_dict()["is_measurement"] is True
    assert metric.coords == pytest.approx((160 / 500 * 1.2, 0.0, 1.2))
    assert metric.sigma is not None and metric.sigma[2] == 0.01


def test_world_tracking_requires_metric_and_pose() -> None:
    p = SP.image_point(Point2(x=0.5, y=0.5), confidence=0.9)
    calibrated = SP.Intrinsics(500, 500, 320, 240, 640, 480, calibrated=True)
    rel3 = SP.lift(p, calibrated, SP.Depth(2.0, 0.5, "estimated"))
    with pytest.raises(SP.SpatialError):
        SP.to_world(rel3, tf.make((0, 0, 0)), tracker="webxr")
    metric = SP.lift(p, calibrated, SP.Depth(2.0, 0.02, "measured"))
    with pytest.raises(SP.SpatialError):
        SP.to_world(metric, None, tracker=None)
    pose = tf.make((1.0, 0.0, 0.0), (0.0, 90.0, 0.0))
    w = SP.to_world(metric, pose, tracker="webxr")
    assert w.level == "world_tracked" and w.frame == "world:webxr"
    assert w.coords == pytest.approx(tf.apply(pose, (0.0, 0.0, 2.0)))
    # the anchor remembers its space
    assert SP.Anchor("a", w).space == "world"
    assert SP.Anchor("b", p).space == "screen"
    assert SP.Anchor("c", rel3).space == "camera"


def test_spatial_capabilities_and_validation() -> None:
    assert SP.capabilities()["levels"] == ["image_2d", "relative_3d"]
    assert SP.capabilities(depth_sensor=True, calibrated=True, tracker="arcore")["levels"] == [
        "image_2d",
        "relative_3d",
        "metric_3d",
        "world_tracked",
    ]
    with pytest.raises(SP.SpatialError):
        SP.Depth(-1.0, 0.1, "measured")
    with pytest.raises(SP.SpatialError):
        SP.Intrinsics.assumed(640, 480, hfov_deg=200)
    rel3 = SP.lift(
        SP.image_point(Point2(x=0.5, y=0.5), confidence=1),
        SP.Intrinsics.assumed(64, 48),
        SP.Depth(1, 0.1, "estimated"),
    )
    with pytest.raises(SP.SpatialError):
        SP.ray(rel3, SP.Intrinsics.assumed(64, 48))


# --- explanation --------------------------------------------------------------------------------


def test_scene_structure() -> None:
    s = EX.scene(DESK)
    assert s["schema"] == "perception.scene.v1" and s["spatial_level"] == "image_2d"
    labels = [o["label"] for o in s["objects"]]  # type: ignore[attr-defined]
    assert labels[0] == "laptop"  # sorted by score
    assert s["hands"][0]["gesture"] == "open_palm"  # type: ignore[index]
    assert s["text"][0]["text"] == "Quarterly plan"  # type: ignore[index]


def test_explanation_english_separates_observed_inferred_unknown() -> None:
    e = EX.explain(DESK, "en")
    assert e["summary"].startswith("I can see")  # type: ignore[union-attr]
    assert "not measurements" in e["summary"]  # type: ignore[operator]
    assert any("laptop (93%)" in o for o in e["observed"])  # type: ignore[union-attr]
    assert any("right hand: open palm (91%)" in o for o in e["observed"])  # type: ignore[union-attr]
    assert any("appears to be on" in i and "assumption" in i for i in e["inferred"])  # type: ignore[union-attr]
    ne = " ".join(e["not_established"])  # type: ignore[arg-type]
    assert "no face or identity recognition" in ne and "depth" in ne


def test_explanation_arabic() -> None:
    e = EX.explain(DESK, "ar")
    assert "حاسوب محمول" in e["summary"]  # type: ignore[operator]
    assert any("كف مفتوحة" in o for o in e["observed"])  # type: ignore[union-attr]
    assert any("يبدو أنه على" in i for i in e["inferred"])  # type: ignore[union-attr]
    assert len(EX.LABEL_AR) == 80


def test_explanation_empty_scene_is_honest() -> None:
    e = EX.explain(make(), "en")
    assert "found nothing" in e["summary"]  # type: ignore[operator]
    assert e["observed"] == [] and e["inferred"] == []


def test_context_block_is_compact_data() -> None:
    b = EX.context_block(DESK, age_s=12.4)
    assert b.startswith("captured 12 s ago; processed local_browser")
    assert "image_2d" in b and "inferred (heuristic):" in b and "not established:" in b
    assert len(b) < 4000


# --- intents ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "kind", "lang"),
    [
        ("Vector, observe my environment", "observe", "en"),
        ("What do you see?", "observe", "en"),
        ("analyze my desk please", "observe", "en"),
        ("لاحظ محيطي", "observe", "ar"),
        ("ماذا ترى؟", "observe", "ar"),
        ("read this", "read_text", "en"),
        ("What does this say?", "read_text", "en"),
        ("اقرأ هذا النص", "read_text", "ar"),
        ("Show me the object on the table in 3D", "model_object", "en"),
        ("اعرض الشيء الذي على الطاولة ثلاثي الأبعاد", "model_object", "ar"),
    ],
)
def test_intents(text: str, kind: str, lang: str) -> None:
    i = IN.read(text)
    assert i is not None and i.kind == kind and i.language == lang


@pytest.mark.parametrize(
    "text",
    [
        "hello",
        "model a spur gear with 20 teeth, module 2, in 3D",  # Reality, not perception
        "read the paper https://arxiv.org/abs/2401.00001",  # research tool
        "read docs/architecture.md",  # file tool
        "what is the capital of France?",
        "",
    ],
)
def test_non_intents(text: str) -> None:
    assert IN.read(text, has_observation=True) is None


def test_scene_questions_need_an_observation() -> None:
    assert IN.read("what is on the table?") is None
    i = IN.read("what is on the table?", has_observation=True)
    assert i is not None and i.kind == "scene_question"
    i = IN.read("كم عدد الأكواب على الطاولة؟", has_observation=True)
    assert i is not None and i.kind == "scene_question" and i.language == "ar"
