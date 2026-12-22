"""Capability 5: generic human body model, checked against independent references.

* Winter's composite segments (forearm+hand, total arm, foot+leg, total leg) come from the same
  Dempster data set as the single segments: recomputing them from the single segments and the
  Drillis & Contini lengths is a consistency check of both tables (not an independent source).
  The foot+leg and total-leg values depend on where the foot CoM is assumed (see _chain).
* Drillis & Contini standing heights must agree with the segment lengths they imply.
* The Rajagopal 2016 OpenSim model (a separate data set) cross-checks the mass fractions.
* Standing centre of mass height: about 0.55-0.58 H in the biomechanics literature.
* The shoulder moment is checked against a hand calculation.
"""

from __future__ import annotations

import math

import pytest

from vector.forge import body as B

L, S, H = B.LENGTHS, B.SEGMENTS, B.HEIGHTS


def _chain(*names: str) -> float:
    parts, start = [], 0.0
    for n in names:
        # the foot is always the last link: its CoM is assumed half an ankle height below the
        # malleolus (between 0 and the full height the result moves by about 6 %, so the
        # tolerance for the leg composites is wide and the doc says so)
        com = 0.5 * H["ankle"] if n == "foot" else S[n].com_prox * L[n]
        length = 0.0 if n == "foot" else L[n]
        parts.append((S[n].mass, start, com))
        start += length
    return B.composite_com(parts)


@pytest.mark.parametrize(
    ("composite", "chain", "length", "tol"),
    [
        ("forearm_hand", ("forearm", "hand"), L["forearm"], 0.01),
        ("total_arm", ("upper_arm", "forearm", "hand"), L["upper_arm"] + L["forearm"], 0.03),
        ("foot_leg", ("leg", "foot"), L["leg"], 0.05),
        ("total_leg", ("thigh", "leg", "foot"), L["thigh"] + L["leg"], 0.05),
    ],
)
def test_composite_segments_match_winters_separate_values(
    composite: str, chain: tuple[str, ...], length: float, tol: float
) -> None:
    got = _chain(*chain) / length
    want = S[composite].com_prox
    assert abs(got - want) / want < tol, (composite, got, want)
    assert math.isclose(sum(S[n].mass for n in chain), S[composite].mass, abs_tol=1e-9)


def test_standing_heights_agree_with_the_segment_lengths() -> None:
    assert math.isclose(H["shoulder"] - H["elbow"], L["upper_arm"], abs_tol=0.003)
    assert math.isclose(H["elbow"] - H["wrist"], L["forearm"], abs_tol=0.003)
    assert math.isclose(H["wrist"] - H["fingertip"], L["hand"], abs_tol=0.003)
    assert math.isclose(H["hip"] - H["knee"], L["thigh"], abs_tol=0.003)
    assert math.isclose(H["knee"] - H["ankle"], L["leg"], abs_tol=0.003)


def test_mass_fractions_sum_to_one_and_agree_with_the_rajagopal_model() -> None:
    assert B.segments(1.75, 70)["mass_fraction_sum"] == 1.0
    assert math.isclose(S["hat"].mass + 2 * S["total_leg"].mass, 1.0, abs_tol=1e-9)
    for name, frac in B.RAJAGOPAL_MASS.items():
        if name in ("thigh", "foot"):
            # known differences between the data sets, reported in the docs: Dempster's thigh
            # and foot are lighter (thigh: Zatsiorsky/de Leva also ~40 % heavier)
            assert 1.1 < frac / S[name].mass < 1.5, (name, frac)
        else:
            assert abs(frac / S[name].mass - 1) < 0.10, (name, frac, S[name].mass)


def test_rom_agrees_with_the_independent_model_where_both_give_a_value() -> None:
    both = [m for m in B.ROM if m.rajagopal_deg is not None]
    assert len(both) >= 12
    assert len(both) == 16
    # all 16 within 15°, as the doc claims (references disagree by up to 10-30° in general)
    assert all(abs(m.max_deg - m.rajagopal_deg) <= 15 for m in both)  # type: ignore[operator]
    assert {(m.joint, m.motion) for m in both if m.max_deg == m.rajagopal_deg} >= {
        ("elbow", "flexion"),
        ("hip", "flexion"),
        ("hip", "extension"),
    }


def test_upright_standing_com_is_at_the_published_height() -> None:
    p = B.pose(1.75, 70)
    assert 0.54 <= p["com_height_fraction"] <= 0.58
    assert p["com_over_foot"] and p["warnings"] == [] and p["mass_fraction_modelled"] == 1.0
    assert p["joints"]["vertex"][1] == pytest.approx(1.75, abs=1e-3)
    assert p["joints"]["shoulder"][1] == pytest.approx(H["shoulder"] * 1.75, abs=1e-3)


def test_a_squat_moves_the_com_down_and_reports_the_derived_hip_angle() -> None:
    p = B.pose(1.75, 70, {"trunk_lean": 45, "knee_flexion": 60, "ankle_dorsiflexion": 20})
    assert p["com_m"][1] < B.pose(1.75, 70)["com_m"][1] - 0.15
    assert p["hip_flexion_deg"] == pytest.approx(85.0)
    assert p["com_over_foot"]


def test_out_of_range_angles_are_flagged_not_silently_accepted() -> None:
    p = B.pose(1.75, 70, {"knee_flexion": 170})
    assert any("knee_flexion" in w for w in p["warnings"])
    deep = B.pose(1.75, 70, {"trunk_lean": 90, "knee_flexion": 0})
    assert deep["hip_flexion_deg"] == 90 and not deep["warnings"]
    hyper = B.pose(1.75, 70, {"trunk_lean": 90, "knee_flexion": 135, "ankle_dorsiflexion": 20})
    assert any("hip flexion" in w for w in hyper["warnings"])
    with pytest.raises(B.BodyError):
        B.pose(1.75, 70, {"neck_twist": 10})
    with pytest.raises(B.BodyError):
        B.pose(1.75, 70, {"knee_flexion": float("nan")})


def test_shoulder_moment_matches_a_hand_calculation() -> None:
    """Arithmetic and table lookup check (same constants), not an independent physics source."""
    h, m, pay = 1.75, 70.0, 5.0
    ua, fa, hd = L["upper_arm"] * h, L["forearm"] * h, L["hand"] * h
    hand_d = ua + fa + 0.506 * hd
    md = 0.028 * m * 0.436 * ua + 0.016 * m * (ua + 0.43 * fa) + (0.006 * m + pay) * hand_d
    out = B.shoulder_load(h, m, pay, 90)
    assert out["shoulder_moment_nm"] == pytest.approx(9.80665 * md, rel=1e-4)
    assert out["shoulder_moment_nm"] == pytest.approx(43.47, abs=0.01)
    assert B.shoulder_load(h, m, pay, 0)["shoulder_moment_nm"] == 0.0  # arm hanging: no lever
    assert B.shoulder_load(h, m, pay, 45)["shoulder_moment_nm"] == pytest.approx(
        out["shoulder_moment_nm"] * math.sin(math.radians(45)), rel=1e-3
    )


def test_reach_envelope_is_bounded_by_the_arm_length() -> None:
    r = B.reach(1.75)
    assert r["max_reach_m"] == pytest.approx((0.186 + 0.146 + 0.108) * 1.75)
    dist = [math.hypot(x, z) for x, z in r["points"]]
    assert max(dist) <= r["max_reach_m"] + 1e-3
    assert min(dist) >= r["min_reach_m"] - 1e-3
    assert r["overhead_fingertip_height_m"] == pytest.approx((0.818 + 0.44) * 1.75)


@pytest.mark.parametrize(("h", "m"), [(0.5, 70), (2.5, 70), (1.7, 10), (1.7, float("inf"))])
def test_sizes_outside_the_adult_data_are_refused(h: float, m: float) -> None:
    with pytest.raises(B.BodyError):
        B.segments(h, m)


def test_every_result_names_its_sources_and_the_generic_model_note() -> None:
    for out in (
        B.segments(1.7, 65),
        B.rom(),
        B.pose(1.7, 65),
        B.reach(1.7),
        B.shoulder_load(1.7, 65),
    ):
        assert out["sources"] and "not medical advice" in out["note"]
    assert {r["joint"] for r in B.rom("knee")["ranges"]} == {"knee"}
    with pytest.raises(B.BodyError):
        B.rom("tail")


def test_the_tool_reply_states_values_inputs_warnings_and_sources() -> None:
    import asyncio

    from vector.tools.forge import BodyArgs, _body

    def run(**kw: object) -> str:
        return asyncio.run(_body(BodyArgs(**kw), None)).text  # type: ignore[arg-type]

    assert "knee flexion 135°" in run(action="rom", joint="knee")
    load = run(action="shoulder_load", payload_kg=5)
    assert "43.47 N·m" in load and "5 kg" in load and "Winter" in load
    bad = run(action="pose", angles={"knee_flexion": 170})
    assert "Warnings:" in bad and "knee_flexion" in bad
    assert "upper arm 1.96 kg" in run(action="segments")


def test_segment_inertia_agrees_with_the_rajagopal_model() -> None:
    """Independent data set: radius of gyration / segment length from Rajagopal2016.osim."""
    for name, rg in B.RAJAGOPAL_RG.items():
        assert abs(rg / S[name].rg_cm - 1) < 0.15, (name, rg, S[name].rg_cm)  # type: ignore[operator]
    seg = {r["segment"]: r for r in B.segments(1.75, 70)["segments"]}
    thigh = seg["thigh"]
    assert thigh["inertia_cm_kg_m2"] == pytest.approx(
        thigh["mass_kg"] * (0.323 * thigh["length_m"]) ** 2, rel=1e-3
    )


def test_head_and_foot_fractions_are_not_applied_to_lengths_they_do_not_describe() -> None:
    """Review: Winter's head-neck CoM (1.000) and Rg refer to C7-T1 to the ear canal, the foot's
    to malleolus to metatarsal II; applied to shoulder-vertex or heel-toe they put the head CoM
    at the top of the skull and gave a head inertia larger than the thigh's."""
    seg = {r["segment"]: r for r in B.segments(1.75, 70)["segments"]}
    for name in ("head_neck", "foot"):
        assert seg[name]["com_from_proximal_m"] is None
        assert seg[name]["inertia_cm_kg_m2"] is None
        assert "not applied" in seg[name]["length_basis"]
    assert "knuckle" in seg["hand"]["length_basis"]
    p = B.pose(1.75, 70)
    # the head CoM sits below the vertex (ear canal approximated at eye height)
    assert p["com_m"][1] < 0.58 * 1.75


def test_pose_angles_are_bounded_and_unknown_names_are_not_echoed_in_full() -> None:
    from pydantic import ValidationError

    from vector.tools.forge import BodyArgs

    with pytest.raises(ValidationError):
        BodyArgs(action="pose", angles={"knee_flexion": 1e308})
    with pytest.raises(ValidationError):
        BodyArgs(action="pose", angles={"k" * 40: 1.0})
    with pytest.raises(B.BodyError) as err:
        B.check_pose({"x" * 100: 1.0})
    assert "x" * 33 not in str(err.value)
