"""Reality Engine V0: geometry, scene model, assembly kinematics, simulation interface, requests."""

from __future__ import annotations

import base64
import json
import math
import struct
from typing import Any

import pytest
from pydantic import ValidationError

from vector.reality import engine as E
from vector.reality import gears as G
from vector.reality import generators as GEN
from vector.reality import kinematics as K
from vector.reality import materials as MAT
from vector.reality import mesh as M
from vector.reality import request as R
from vector.reality import simulation as S
from vector.reality import templates as TPL
from vector.reality.scene import SCHEMA, SceneDocument

A20 = math.radians(20)


def spec(z: int, backlash: float = 0.0001, bore: float = 0.012) -> G.GearSpec:
    return G.GearSpec(z, 0.002, A20, 0.02, bore, backlash)


@pytest.fixture(scope="module")
def pair() -> tuple[SceneDocument, list[G.PairAnalysis]]:
    return TPL.build_gear_train(TPL.GearTrainRequest(teeth=[24, 36], module_mm=2))


@pytest.fixture(scope="module")
def built(pair: tuple[SceneDocument, list[G.PairAnalysis]]) -> E.Built:
    return E.build(pair[0])


# ---- meshes ---------------------------------------------------------------------------------


def test_extruded_box_is_a_closed_oriented_solid_with_exact_volume() -> None:
    g = GEN.generate("box", {"x_m": 0.1, "y_m": 0.2, "z_m": 0.3})
    assert g.report.valid and g.report.closed and g.report.oriented
    assert g.report.volume_m3 == pytest.approx(0.006, rel=1e-12)
    assert g.report.euler == 2


def test_validation_catches_an_open_mesh_and_a_flipped_triangle() -> None:
    m = M.extrude(M.Profile(M.rectangle(1, 1)), 1)
    assert M.validate(m).valid
    holed = M.Mesh(positions=list(m.positions), triangles=m.triangles[:-1])
    assert not M.validate(holed).closed
    a, b, c = m.triangles[0]
    flipped = M.Mesh(positions=list(m.positions), triangles=[(a, c, b), *m.triangles[1:]])
    assert not M.validate(flipped).valid


def test_plate_with_holes_has_the_expected_genus() -> None:
    g = GEN.generate(
        "plate",
        {
            "width_m": 0.1,
            "height_m": 0.05,
            "thickness_m": 0.005,
            "holes": [{"x_m": -0.02, "y_m": 0, "d_m": 0.01}, {"x_m": 0.02, "y_m": 0, "d_m": 0.01}],
        },
    )
    assert g.report.valid
    assert g.report.euler == 2 - 2 * 2
    assert g.volume_error < 1e-9


def test_shaft_volume_matches_the_polygonal_pappus_volume() -> None:
    g = GEN.generate("shaft", {"diameter_m": 0.01, "length_m": 0.1})
    assert g.report.valid
    assert g.volume_error < 1e-9
    assert g.report.volume_m3 < g.info["smooth_volume_m3"]


@pytest.mark.parametrize(
    ("kind", "params"),
    [
        ("box", {"x_m": -1, "y_m": 1, "z_m": 1}),
        ("box", {"x_m": float("nan"), "y_m": 1, "z_m": 1}),
        ("box", {"x_m": 1, "y_m": 1, "z_m": 1, "colour": "red"}),
        ("shaft", {"diameter_m": 0.01, "length_m": 0.0}),
        (
            "plate",
            {
                "width_m": 0.1,
                "height_m": 0.05,
                "thickness_m": 0.005,
                "holes": [{"x_m": 0.049, "y_m": 0, "d_m": 0.01}],
            },
        ),
        (
            "spur_gear",
            {"teeth": 3, "module_m": 0.002, "pressure_angle_rad": A20, "face_width_m": 0.02},
        ),
        ("teapot", {}),
    ],
)
def test_invalid_dimensions_are_rejected(kind: str, params: dict[str, Any]) -> None:
    with pytest.raises((GEN.GeneratorError, M.MeshError)):
        GEN.generate(kind, params)


def test_render_buffers_are_little_endian_and_consistent() -> None:
    m = G.body(spec(24))
    b = M.buffers(m)
    assert b["encoding"] == "base64-le"
    pos = base64.b64decode(str(b["positions"]))
    idx = base64.b64decode(str(b["indices"]))
    n = len(pos) // 12
    assert len(base64.b64decode(str(b["normals"]))) == len(pos)
    assert max(struct.unpack(f"<{len(idx) // 4}I", idx)) < n


# ---- gears ----------------------------------------------------------------------------------


@pytest.mark.parametrize("z", [12, 24, 36, 80])
def test_gear_body_is_a_valid_solid_whose_volume_is_profile_area_times_width(z: int) -> None:
    g = spec(z, bore=0.0 if z == 12 else 0.012)
    rep = M.validate(G.body(g))
    assert rep.valid, rep.problems
    assert rep.volume_m3 == pytest.approx(G.profile(g).area() * 0.02, rel=1e-9)


def test_gear_dimensions_follow_the_standard_formulas() -> None:
    d = G.dimensions(spec(24))
    assert d.pitch_radius == pytest.approx(0.024)
    assert d.base_radius == pytest.approx(0.024 * math.cos(A20))
    assert d.tip_radius == pytest.approx(0.026)
    assert d.root_radius == pytest.approx(0.024 - 0.0025)


def test_gear_checks_warn_about_undercut_and_reject_pointed_teeth() -> None:
    assert any("undercut" in w for w in G.check(spec(12, bore=0)).warnings)
    assert all("undercut" not in w for w in G.check(spec(18)).warnings)
    assert G.check(G.GearSpec(24, 0.002, math.radians(10), 0.02)).errors
    assert G.check(G.GearSpec(24, 0.002, A20, 0.02, backlash_m=0.001)).errors


def test_a_standard_pair_meshes_with_measured_clearance_near_theory() -> None:
    a = G.analyse_pair(spec(24), spec(36))
    assert a.meshed and not a.errors
    assert a.values["contact_ratio"] == pytest.approx(1.647, abs=0.01)
    lo = a.values["min_flank_clearance_m"]
    theory = a.values["expected_flank_clearance_m"]
    assert lo > 0
    assert abs(lo - theory) < 0.25 * theory


def test_wrong_phase_is_detected_as_interference(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(G, "initial_phase", lambda z2: math.pi)
    a = G.analyse_pair(spec(24), spec(36))
    assert not a.meshed
    assert any("interfer" in e or "overlap" in e for e in a.errors)


def test_incompatible_pairs_are_not_declared_meshed() -> None:
    assert not G.analyse_pair(spec(24), spec(36), 0.0599).meshed  # closer than standard
    wide = G.analyse_pair(spec(24), spec(36), 0.0610)
    assert not wide.meshed and wide.values["contact_ratio"] < 1.2
    other_module = G.GearSpec(36, 0.0025, A20, 0.02, 0.012, 0.0001)
    assert not G.analyse_pair(spec(24), other_module).meshed


# ---- scene document ------------------------------------------------------------------------


def test_scene_is_reproducible_and_canonical(pair: tuple[SceneDocument, Any]) -> None:
    doc = pair[0]
    again, _ = TPL.build_gear_train(TPL.GearTrainRequest(teeth=[24, 36], module_mm=2))
    assert doc.digest() == again.digest()
    data = json.loads(doc.canonical())
    assert data["schema"] == SCHEMA
    assert SceneDocument.model_validate(data).digest() == doc.digest()


def test_scene_records_where_every_parameter_came_from(pair: tuple[SceneDocument, Any]) -> None:
    doc = pair[0]
    assert doc.parameter("z1").source == "user"
    assert doc.parameter("module").source == "user"
    assert doc.parameter("pressure_angle").source == "default"
    assert doc.parameter("ratio_overall").source == "derived"
    assert doc.parameter("ratio_overall").value == pytest.approx(-24 / 36)
    assert not doc.parameter("ratio_overall").editable


def _mutate(doc: SceneDocument, fn: Any) -> dict[str, Any]:
    data = json.loads(doc.canonical())
    fn(data)
    return data


@pytest.mark.parametrize(
    "fn",
    [
        lambda d: d["components"].append(dict(d["components"][0])),  # duplicate id
        lambda d: d["components"][-1].update(parent="nowhere"),
        lambda d: d["components"][-1].update(material="unobtainium"),
        lambda d: d["joints"][0].update(child="nowhere"),
        lambda d: d["drivers"][0].update(joint="nowhere"),
        lambda d: d["components"][0]["transform"].update(rotation=[0, 0, 0, 2]),
        lambda d: d.update(units="imperial"),
        lambda d: d.update(script="import os"),
    ],
)
def test_invalid_scene_documents_are_rejected(pair: tuple[SceneDocument, Any], fn: Any) -> None:
    with pytest.raises(ValidationError):
        SceneDocument.model_validate(_mutate(pair[0], fn))


def test_parent_cycles_are_rejected(pair: tuple[SceneDocument, Any]) -> None:
    def cycle(d: dict[str, Any]) -> None:
        by = {c["id"]: c for c in d["components"]}
        by["shaft_1"]["parent"] = "gear_1"

    with pytest.raises(ValidationError):
        SceneDocument.model_validate(_mutate(pair[0], cycle))


# ---- materials -----------------------------------------------------------------------------


def test_materials_separate_appearance_from_engineering_data() -> None:
    steel = MAT.LIBRARY["steel_1045"]
    assert steel.physical is not None and steel.physical.density_kg_m3 > 7000
    assert MAT.LIBRARY["indicator_amber"].physical is None
    assert MAT.resolve("Brass") is MAT.LIBRARY["brass_c360"]
    assert MAT.resolve("نحاس") is MAT.LIBRARY["brass_c360"]
    assert MAT.resolve("vibranium") is None


# ---- engine and kinematics -----------------------------------------------------------------


def test_every_component_builds_as_a_valid_solid(built: E.Built) -> None:
    assert set(built.components) == {
        "base",
        "plate_rear",
        "plate_front",
        "shaft_1",
        "shaft_2",
        "gear_1",
        "gear_2",
    }
    for cid, c in built.components.items():
        assert c["mesh"]["valid"], cid
        assert c["volume_relative_error"] < 1e-9, cid
    assert built.components["gear_2"]["mass_kg"] > built.components["gear_1"]["mass_kg"]
    assert built.kinematics.ok and not built.warnings


def test_ratio_and_direction_follow_minus_z1_over_z2(built: E.Built) -> None:
    laws = built.kinematics.laws
    assert laws["j_shaft_1"].rate == pytest.approx(12 * 2 * math.pi / 60)
    assert laws["j_shaft_2"].rate / laws["j_shaft_1"].rate == pytest.approx(-24 / 36)


def test_motion_is_deterministic_and_keeps_the_mesh_phase(
    pair: tuple[SceneDocument, Any], built: E.Built
) -> None:
    doc = pair[0]
    q10 = built.kinematics.laws["j_shaft_1"].q0
    q20 = built.kinematics.laws["j_shaft_2"].q0
    for t in (0.0, 0.37, 1.0, 12.5, 1000.0):
        a = K.state(doc, built.kinematics, t)
        b = K.state(doc, built.kinematics, t)
        assert a == b
        q = K.coordinates(built.kinematics, t)
        assert q["j_shaft_2"] - q20 == pytest.approx(-(24 / 36) * (q["j_shaft_1"] - q10), abs=1e-9)
    with pytest.raises(ValueError):
        K.coordinates(built.kinematics, float("inf"))


def test_children_follow_their_joint_and_stay_on_the_axis(
    pair: tuple[SceneDocument, Any], built: E.Built
) -> None:
    doc = pair[0]
    s0 = K.state(doc, built.kinematics, 0.0)["components"]
    s1 = K.state(doc, built.kinematics, 2.0)["components"]
    assert isinstance(s0, dict) and isinstance(s1, dict)
    for cid in ("gear_1", "gear_2", "shaft_1"):
        assert s1[cid]["translation"] == pytest.approx(s0[cid]["translation"], abs=1e-12)
        assert s1[cid]["rotation"] != pytest.approx(s0[cid]["rotation"])
    assert s1["base"] == s0["base"]


def test_over_constrained_couplings_are_reported(pair: tuple[SceneDocument, Any]) -> None:
    def two_drivers(d: dict[str, Any]) -> None:
        d["drivers"].append({"joint": "j_shaft_2", "kind": "constant_rate", "rate": 1.0})

    doc = SceneDocument.model_validate(_mutate(pair[0], two_drivers))
    res = K.resolve(doc)
    assert not res.ok
    assert any("over-constrained" in e for e in res.errors)


def test_coupling_with_the_wrong_centre_distance_is_rejected(
    pair: tuple[SceneDocument, Any],
) -> None:
    def far(d: dict[str, Any]) -> None:
        d["couplings"][0]["centre_distance_m"] = 0.07

    res = K.resolve(SceneDocument.model_validate(_mutate(pair[0], far)))
    assert not res.ok


def test_joint_limits_are_reported() -> None:
    doc, _ = TPL.build_gear_train(TPL.GearTrainRequest(teeth=[24, 36], module_mm=2))

    def limit(d: dict[str, Any]) -> None:
        d["joints"][0]["upper"] = d["joints"][0]["initial"] + 0.1

    doc = SceneDocument.model_validate(_mutate(doc, limit))
    res = K.resolve(doc)
    assert K.state(doc, res, 0.0)["limit_violations"] == []
    assert K.state(doc, res, 10.0)["limit_violations"]


def test_gear_trains_chain_ratios_and_alternate_direction() -> None:
    doc, analyses = TPL.build_gear_train(
        TPL.GearTrainRequest(teeth=[20, 30, 24, 40], module_mm=1.5)
    )
    assert all(a.meshed for a in analyses)
    res = K.resolve(doc)
    r1 = res.laws["j_shaft_1"].rate
    assert res.laws["j_shaft_4"].rate / r1 == pytest.approx((-20 / 30) * (-30 / 24) * (-24 / 40))
    assert doc.parameter("ratio_overall").value == pytest.approx(-20 / 40)


def test_template_refuses_to_build_a_pair_that_does_not_mesh() -> None:
    with pytest.raises(TPL.TemplateError):
        TPL.build_gear_train(
            TPL.GearTrainRequest(teeth=[24, 36], module_mm=2, centre_distance_mm=59)
        )
    with pytest.raises(ValidationError):
        TPL.GearTrainRequest(teeth=[5, 36], module_mm=2)
    with pytest.raises(ValidationError):
        TPL.GearTrainRequest(teeth=[24, 36], module_mm=2, gear_materials=["unobtainium"])


# ---- edits ---------------------------------------------------------------------------------


def test_parameter_edits_rebuild_dependent_geometry(pair: tuple[SceneDocument, Any]) -> None:
    doc = pair[0]
    r = E.edit(doc, [{"op": "set_parameter", "id": "z1", "value": 30}])
    assert r.doc.version == doc.version + 1
    assert r.doc.parameter("z1").value == 30
    assert r.changes["gear_1"] == "regenerated"
    assert r.doc.parameter("ratio_overall").value == pytest.approx(-30 / 36)
    assert r.analyses and all(a.meshed for a in r.analyses)


def test_style_edits_do_not_regenerate_geometry(pair: tuple[SceneDocument, Any]) -> None:
    r = E.edit(
        pair[0],
        [
            {"op": "set_material", "component": "gear_2", "material": "acetal_pom"},
            {"op": "set_visible", "component": "plate_front", "visible": False},
        ],
    )
    assert r.changes["gear_2"] == "restyled"
    assert r.changes["plate_front"] == "restyled"
    assert r.changes["gear_1"] == "unchanged"
    kept = E.edit(r.doc, [{"op": "set_parameter", "id": "module", "value": 3}])
    assert kept.doc.component("gear_2").material == "acetal_pom"
    assert kept.doc.component("plate_front").visible is False


@pytest.mark.parametrize(
    "edit",
    [
        {"op": "set_parameter", "id": "z1", "value": 5},
        {"op": "set_parameter", "id": "ratio_overall", "value": 2},
        {"op": "set_parameter", "id": "nope", "value": 2},
        {"op": "set_material", "component": "gear_1", "material": "unobtainium"},
        {"op": "set_visible", "component": "ghost", "visible": False},
        {"op": "exec", "code": "print(1)"},
    ],
)
def test_invalid_edits_are_rejected(pair: tuple[SceneDocument, Any], edit: dict[str, Any]) -> None:
    with pytest.raises(E.EngineError):
        E.edit(pair[0], [edit])


def test_geometry_cache_reuses_unchanged_components(pair: tuple[SceneDocument, Any]) -> None:
    E.build(pair[0])
    again = E.build(pair[0])
    assert again.timings_ms["cache_hits"] == len(pair[0].components)


# ---- simulation interface ------------------------------------------------------------------


def test_kinematic_solver_reports_everything_required(pair: tuple[SceneDocument, Any]) -> None:
    doc, analyses = pair
    r = S.run("kinematics.gear_train", doc, pair_analyses=[a.as_dict() for a in analyses])
    d = r.as_dict()
    assert r.ok
    assert d["solver"]["version"] and d["solver"]["status"] == "implemented"
    for key in (
        "units",
        "assumptions",
        "boundary_conditions",
        "initial_conditions",
        "inputs",
        "numerical_limitations",
        "validation",
        "uncertainty",
    ):
        assert d[key], key
    assert d["validation"]["status"] == "verified_analytically"
    assert all(c["pass"] for c in d["validation"]["ratio_checks"])


@pytest.mark.parametrize("solver", sorted(s.id for s in S.NOT_IMPLEMENTED))
def test_unimplemented_solvers_say_so_and_compute_nothing(
    pair: tuple[SceneDocument, Any], solver: str
) -> None:
    r = S.run(solver, pair[0])
    assert not r.ok
    assert "not" in r.errors[0] and "implemented" in r.errors[0]
    assert r.outputs == {}
    assert S.REGISTRY[solver].status == "not_implemented"


def test_unknown_solver_is_refused(pair: tuple[SceneDocument, Any]) -> None:
    assert not S.run("magic.everything", pair[0]).ok
    ids = {s["id"] for s in S.catalogue()}
    assert "kinematics.gear_train" in ids and "structural.fea" in ids


# ---- natural-language requests -------------------------------------------------------------

DIRECTIVE = (
    "Create a mechanical assembly with two interlocking gears. Make the primary gear have 24 "
    "teeth and the secondary gear have 36 teeth."
)


def test_the_directive_example_asks_for_the_module_instead_of_inventing_it() -> None:
    assert R.is_modeling_request(DIRECTIVE)
    p = R.parse(DIRECTIVE)
    assert p.teeth == {1: 24, 2: 36}
    assert p.missing() == ["module"]
    q = R.question(p, "en")
    assert "module" in q and "24" in q
    assert "الموديول" in R.question(p, "ar")


def test_a_follow_up_answer_completes_the_request() -> None:
    p = R.merge(R.parse(DIRECTIVE), "2 mm")
    assert p.missing() == []
    req = p.to_request()
    assert req.teeth == [24, 36] and req.module_mm == 2
    assert req.sources["module_mm"] == "user"


def test_delegated_defaults_are_recorded_as_assumed() -> None:
    p = R.merge(R.parse(DIRECTIVE), "use standard values")
    doc, _ = TPL.build_gear_train(p.to_request())
    assert doc.parameter("module").source == "assumed_by_request"
    assert "module" in R.explain(doc, [], "en").lower()


@pytest.mark.parametrize(
    ("text", "teeth", "module"),
    [
        ("build a gear train with 20, 30 and 40 teeth, module 1.5mm", {1: 20, 2: 30, 3: 40}, 1.5),
        ("make a 24-tooth and a 36-tooth gear, module 2", {1: 24, 2: 36}, 2.0),
        (
            "أنشئ مجموعة تروس: الترس الأول ٢٤ سنًا والترس الثاني ٣٦ سنًا، الموديول ٢ مم",
            {1: 24, 2: 36},
            2.0,
        ),
    ],
)
def test_requests_in_english_and_arabic(text: str, teeth: dict[int, int], module: float) -> None:
    assert R.is_modeling_request(text)
    p = R.parse(text)
    assert p.teeth == teeth
    assert p.fields["module_mm"] == module


def test_materials_speed_and_angle_are_extracted() -> None:
    p = R.parse(
        "make two gears with 24 and 36 teeth, module 2 mm, pressure angle 25, 30 rpm, "
        "steel and brass"
    )
    assert p.fields["pressure_angle_deg"] == 25 and p.fields["driver_rpm"] == 30
    assert p.materials == ["steel_1045", "brass_c360"]


@pytest.mark.parametrize(
    "text", ["what is a gear?", "tell me about gearboxes in cars", "hello", "ما هو الترس؟"]
)
def test_questions_about_gears_are_not_modelling_requests(text: str) -> None:
    assert not R.is_modeling_request(text)


def test_explanation_uses_values_from_the_scene(pair: tuple[SceneDocument, Any]) -> None:
    doc, analyses = pair
    en = R.explain(doc, analyses, "en")
    assert "-0.6667" in en and "24, 36" in en and "not a structural" in en
    ar = R.explain(doc, analyses, "ar")
    # negative numbers are isolated left-to-right so Arabic shows "-0.6667", not "0.6667-"
    assert "\u2066-0.6667\u2069" in ar and "\u2066-8.00\u2069" in ar
    assert "\u2066" not in en
