"""General human body model (capability 5): anthropometry, segment inertia, ranges of motion.

A **generic adult** model for engineering use (reach, posture, joint loads, segment mass and
inertia). It is not a model of any particular person or product, and it is not medical
advice. Pure Python, no heavy imports.

Sources (named on every result):

* **Segment mass, centre of mass and radius of gyration**: Dempster's cadaver data as adapted
  by D. A. Winter, *Biomechanics and Motor Control of Human Movement*, 4th ed. (2009),
  Table 4.1. Values taken from the BMClab machine-readable copy (``BSP_DempsterWinter.txt``,
  github.com/demotu/BMC). Dempster's sample was elderly white males: fractions differ for other
  groups (Zatsiorsky / de Leva give a thigh about 40 % heavier).
* **Segment lengths as fractions of stature H**: Drillis & Contini (1966), as reproduced by
  Winter (2009) Fig. 4.1. Transcribed; the internal consistency (shoulder − elbow height = upper
  arm, hip − knee height = thigh, ...) is checked in the tests. A recheck against the printed
  figure is pending.
* **Typical active range of motion (degrees)**: American Academy of Orthopaedic Surgeons,
  *Joint Motion: Method of Measuring and Recording* (1965), as tabulated in Norkin & White,
  *Measurement of Joint Motion*. Transcribed; normal ranges vary by about ±10-30° between
  references and with age and sex.
* **Cross-check model**: Rajagopal et al. (2016), *Full-body musculoskeletal model for muscle-
  driven simulation of human gait*, IEEE TBME 63(10), OpenSim model ``Rajagopal2016.osim``
  (opensim-org/opensim-models): segment mass fractions and joint coordinate limits.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

G = 9.80665

SOURCES: dict[str, str] = {
    "winter-dempster": "D. A. Winter, Biomechanics and Motor Control of Human Movement, 4th ed. "
    "(2009), Table 4.1 (Dempster via Winter), from the BMClab copy BSP_DempsterWinter.txt",
    "drillis-contini": "R. Drillis and R. Contini (1966), segment lengths as fractions of "
    "stature, as reproduced in Winter (2009) Fig. 4.1 (transcribed)",
    "aaos-1965": "AAOS, Joint Motion: Method of Measuring and Recording (1965), as tabulated in "
    "Norkin & White, Measurement of Joint Motion (transcribed; typical adult active ROM)",
    "rajagopal-2016": "Rajagopal et al. (2016) IEEE TBME 63(10), OpenSim Rajagopal2016.osim "
    "(segment masses, coordinate limits) - cross-check only",
}

NOTE = (
    "Generic adult model for engineering estimates (reach, posture, segment loads). Population "
    "fractions, not a measurement of any person; not medical advice. Real people vary widely "
    "(segment fractions by a few percent, ranges of motion by 10-30 degrees)."
)


@dataclass(frozen=True)
class Segment:
    """Dempster/Winter parameters: mass fraction of body mass; CoM and radius of gyration as
    fractions of the segment length (CoM from the proximal end; Rg about the CoM)."""

    name: str
    definition: str
    mass: float
    com_prox: float
    rg_cm: float | None


# Winter (2009) Table 4.1 via BSP_DempsterWinter.txt (columns Mass, CM prox, Rg CM)
SEGMENTS: dict[str, Segment] = {
    "hand": Segment("hand", "wrist axis to knuckle II middle finger", 0.006, 0.506, 0.297),
    "forearm": Segment("forearm", "elbow axis to ulnar styloid", 0.016, 0.430, 0.303),
    "upper_arm": Segment("upper_arm", "glenohumeral axis to elbow axis", 0.028, 0.436, 0.322),
    "forearm_hand": Segment("forearm_hand", "elbow axis to ulnar styloid", 0.022, 0.682, 0.468),
    "total_arm": Segment("total_arm", "glenohumeral joint to ulnar styloid", 0.050, 0.530, 0.368),
    "foot": Segment("foot", "lateral malleolus to head metatarsal II", 0.0145, 0.500, 0.475),
    "leg": Segment("leg", "femoral condyles to medial malleolus", 0.0465, 0.433, 0.302),
    "thigh": Segment("thigh", "greater trochanter to femoral condyles", 0.100, 0.433, 0.323),
    "foot_leg": Segment("foot_leg", "femoral condyles to medial malleolus", 0.061, 0.606, 0.416),
    "total_leg": Segment(
        "total_leg", "greater trochanter to medial malleolus", 0.161, 0.447, 0.326
    ),
    "head_neck": Segment("head_neck", "C7-T1 and 1st rib to ear canal", 0.081, 1.000, 0.495),
    "trunk": Segment("trunk", "greater trochanter to glenohumeral joint", 0.497, 0.500, None),
    "hat": Segment(
        "hat", "head, arms and trunk: greater trochanter to glenohumeral joint", 0.678, 0.626, 0.496
    ),
}

# Drillis & Contini (1966) via Winter Fig. 4.1: fractions of stature H
LENGTHS: dict[str, float] = {
    "upper_arm": 0.186,
    "forearm": 0.146,
    "hand": 0.108,
    "thigh": 0.245,
    "leg": 0.246,
    "foot_length": 0.152,
    "foot_width": 0.055,
    "shoulder_width": 0.259,
    "hip_width": 0.191,
    "head_top_to_chin": 0.130,
}
HEIGHTS: dict[str, float] = {  # standing heights above the floor, fractions of H
    "eye": 0.936,
    "chin": 0.870,
    "shoulder": 0.818,
    "elbow": 0.630,
    "wrist": 0.485,
    "fingertip": 0.377,
    "hip": 0.530,  # greater trochanter
    "knee": 0.285,
    "ankle": 0.039,
}


@dataclass(frozen=True)
class Motion:
    joint: str
    motion: str
    max_deg: float
    rajagopal_deg: float | None  # the cross-check model's coordinate limit (None: not modelled)


# AAOS (1965) via Norkin & White; Rajagopal2016.osim coordinate limits for comparison
ROM: tuple[Motion, ...] = (
    Motion("shoulder", "flexion", 180, None),
    Motion("shoulder", "extension", 60, None),
    Motion("shoulder", "abduction", 180, None),
    Motion("shoulder", "internal_rotation", 70, None),
    Motion("shoulder", "external_rotation", 90, None),
    Motion("elbow", "flexion", 150, 150),
    Motion("forearm", "pronation", 80, None),
    Motion("forearm", "supination", 80, None),
    Motion("wrist", "flexion", 80, 70),
    Motion("wrist", "extension", 70, 70),
    Motion("wrist", "radial_deviation", 20, 25),
    Motion("wrist", "ulnar_deviation", 30, 35),
    Motion("hip", "flexion", 120, 120),
    Motion("hip", "extension", 30, 30),
    Motion("hip", "abduction", 45, 50),
    Motion("hip", "adduction", 30, 30),
    Motion("hip", "internal_rotation", 45, 40),
    Motion("hip", "external_rotation", 45, 40),
    Motion("knee", "flexion", 135, 120),
    Motion("ankle", "dorsiflexion", 20, 30),
    Motion("ankle", "plantarflexion", 50, 40),
    Motion("subtalar", "inversion", 35, 20),
    Motion("subtalar", "eversion", 15, 20),
)

# Rajagopal2016.osim mass fractions (body mass 75.34 kg) for the cross-check
RAJAGOPAL_MASS: dict[str, float] = {
    "upper_arm": 2.033 / 75.337,
    "forearm": (0.608 * 2) / 75.337,
    "hand": 0.458 / 75.337,
    "thigh": 9.301 / 75.337,
    "leg": 3.708 / 75.337,
    "foot": (0.100 + 1.250 + 0.217) / 75.337,
}

# Rajagopal2016.osim: transverse moment of inertia about the CoM (largest of Ixx, Izz), body
# mass and segment length from the joint offsets -> radius of gyration as a fraction of length
RAJAGOPAL_RG: dict[str, float] = {
    "thigh": math.sqrt(0.1412 / 9.3014) / math.hypot(0.00809, 0.40796, 0.00275),
    "leg": math.sqrt(0.0511 / 3.7075) / math.hypot(0.01, 0.4),
    "upper_arm": math.sqrt(0.013409 / 2.0325) / math.hypot(0.013144, 0.286273, 0.009595),
    "forearm": math.sqrt(0.003213 / 0.6075) / math.hypot(0.008797, 0.235841, 0.01361),
}

_NO_LENGTH_MATCH = {
    "head_neck": "length shown is shoulder height to vertex; Winter's CoM and radius of gyration "
    "refer to C7-T1 to the ear canal, so they are not applied",
    "foot": "length shown is heel to toe; Winter's CoM and radius of gyration refer to the lateral "
    "malleolus to metatarsal II head, so they are not applied",
}
_PRIMARY = ("upper_arm", "forearm", "hand", "thigh", "leg", "foot", "head_neck", "trunk")


class BodyError(ValueError):
    pass


def _check_size(height_m: float, mass_kg: float) -> None:
    if not (math.isfinite(height_m) and 1.0 <= height_m <= 2.3):
        raise BodyError("height_m must be between 1.0 and 2.3 m (adult range of the data)")
    if not (math.isfinite(mass_kg) and 25.0 <= mass_kg <= 250.0):
        raise BodyError("mass_kg must be between 25 and 250 kg")


def _segment_length(name: str, h: float) -> float | None:
    if name in LENGTHS:
        return LENGTHS[name] * h
    if name == "foot":
        return LENGTHS["foot_length"] * h
    if name == "head_neck":  # shoulder height to vertex
        return (1.0 - HEIGHTS["shoulder"]) * h
    if name == "trunk":  # greater trochanter to glenohumeral joint
        return (HEIGHTS["shoulder"] - HEIGHTS["hip"]) * h
    return None


def segments(height_m: float, mass_kg: float) -> dict[str, Any]:
    """Length, mass, centre of mass and moment of inertia of each primary segment."""
    _check_size(height_m, mass_kg)
    rows = []
    for name in _PRIMARY:
        s = SEGMENTS[name]
        length = _segment_length(name, height_m)
        m = s.mass * mass_kg
        row: dict[str, Any] = {
            "segment": name,
            "definition": s.definition,
            "mass_kg": round(m, 4),
            "mass_fraction": s.mass,
            "length_m": None if length is None else round(length, 4),
            "com_from_proximal_m": None if length is None else round(s.com_prox * length, 4),
            "inertia_cm_kg_m2": None,
        }
        if name in _NO_LENGTH_MATCH:
            # Winter's fractions refer to a length this model does not have (head-neck: C7-T1 to
            # the ear canal; foot: malleolus to metatarsal II head); applying them to
            # shoulder-to-vertex or heel-to-toe would be wrong (review), so they are not given
            row["com_from_proximal_m"] = None
            row["length_basis"] = _NO_LENGTH_MATCH[name]
        elif length is not None and s.rg_cm is not None:
            row["inertia_cm_kg_m2"] = round(m * (s.rg_cm * length) ** 2, 6)
        if name == "hand":
            row["length_basis"] = (
                "wrist to fingertip (Drillis & Contini); Winter's hand fractions refer to wrist to "
                "knuckle II, so the hand CoM and inertia are slightly overestimated"
            )
        rows.append(row)
    total = sum(SEGMENTS[n].mass * (1 if n in ("head_neck", "trunk") else 2) for n in _PRIMARY)
    return {
        "height_m": height_m,
        "mass_kg": mass_kg,
        "segments": rows,
        "mass_fraction_sum": round(total, 4),  # both sides of each limb + head-neck + trunk
        "sources": [SOURCES["winter-dempster"], SOURCES["drillis-contini"]],
        "note": NOTE,
    }


def rom(joint: str | None = None) -> dict[str, Any]:
    rows = [
        {
            "joint": m.joint,
            "motion": m.motion,
            "typical_max_deg": m.max_deg,
            "rajagopal_model_limit_deg": m.rajagopal_deg,
        }
        for m in ROM
        if joint is None or m.joint == joint
    ]
    if not rows:
        raise BodyError(
            f"unknown joint {(joint or '')[:32]!r}; known: {sorted({m.joint for m in ROM})}"
        )
    return {
        "ranges": rows,
        "sources": [SOURCES["aaos-1965"], SOURCES["rajagopal-2016"]],
        "note": NOTE,
    }


def _limit(joint: str, motion: str) -> float:
    for m in ROM:
        if m.joint == joint and m.motion == motion:
            return m.max_deg
    raise KeyError((joint, motion))


# sagittal-plane pose angles (degrees) and their allowed span from the ROM table
POSE_LIMITS: dict[str, tuple[float, float]] = {
    "shoulder_flexion": (-_limit("shoulder", "extension"), _limit("shoulder", "flexion")),
    "elbow_flexion": (0.0, _limit("elbow", "flexion")),
    "knee_flexion": (0.0, _limit("knee", "flexion")),
    "ankle_dorsiflexion": (-_limit("ankle", "plantarflexion"), _limit("ankle", "dorsiflexion")),
    "trunk_lean": (-30.0, 90.0),  # forward lean of the trunk from vertical (lumbar + pelvis)
}


def check_pose(angles: dict[str, float]) -> list[str]:
    """Angles outside the typical range of motion (as readable messages); unknown names raise."""
    out = []
    for k, v in angles.items():
        if k not in POSE_LIMITS:
            raise BodyError(f"unknown pose angle {k[:32]!r}; known: {sorted(POSE_LIMITS)}")
        if not math.isfinite(v):
            raise BodyError(f"{k} must be a finite number of degrees")
        lo, hi = POSE_LIMITS[k]
        if not lo <= v <= hi:
            out.append(f"{k} = {v:g}° is outside the typical range {lo:g}° to {hi:g}°")
    return out


_EAR_FRACTION = (HEIGHTS["eye"] - HEIGHTS["shoulder"]) / (1.0 - HEIGHTS["shoulder"])


def _pt(x: float, z: float) -> tuple[float, float]:
    return (round(x, 4), round(z, 4))


def pose(height_m: float, mass_kg: float, angles: dict[str, float] | None = None) -> dict[str, Any]:
    """Sagittal-plane stick figure (x forward, z up, foot on the floor) and whole-body CoM.

    Both limbs of a pair move together (a symmetric posture). Angles: shoulder flexion
    (arm forward), elbow flexion, knee flexion, ankle dorsiflexion (shank forward over the
    foot) and trunk lean from vertical. The hip flexion follows (trunk relative to thigh) and
    is checked against its typical range. All zero is upright standing, arms hanging.
    """
    _check_size(height_m, mass_kg)
    a = {k: 0.0 for k in POSE_LIMITS} | (angles or {})
    warnings = check_pose(a)
    h = height_m
    r = math.radians
    ankle = (0.0, HEIGHTS["ankle"] * h)
    leg, thigh = LENGTHS["leg"] * h, LENGTHS["thigh"] * h
    # absolute angles from vertical (forward positive)
    shank_abs = r(a["ankle_dorsiflexion"])
    knee = (ankle[0] + leg * math.sin(shank_abs), ankle[1] + leg * math.cos(shank_abs))
    thigh_abs = shank_abs - r(a["knee_flexion"])
    hip = (knee[0] + thigh * math.sin(thigh_abs), knee[1] + thigh * math.cos(thigh_abs))
    trunk_abs = r(a["trunk_lean"])
    trunk_len = (HEIGHTS["shoulder"] - HEIGHTS["hip"]) * h
    shoulder = (hip[0] + trunk_len * math.sin(trunk_abs), hip[1] + trunk_len * math.cos(trunk_abs))
    head_len = (1.0 - HEIGHTS["shoulder"]) * h
    vertex = (
        shoulder[0] + head_len * math.sin(trunk_abs),
        shoulder[1] + head_len * math.cos(trunk_abs),
    )
    ua, fa, hd = (LENGTHS[k] * h for k in ("upper_arm", "forearm", "hand"))
    arm_abs = trunk_abs + math.pi - r(a["shoulder_flexion"])  # hanging = pointing down
    elbow = (shoulder[0] + ua * math.sin(arm_abs), shoulder[1] + ua * math.cos(arm_abs))
    fore_abs = arm_abs - r(a["elbow_flexion"])
    wrist = (elbow[0] + fa * math.sin(fore_abs), elbow[1] + fa * math.cos(fore_abs))
    tip = (wrist[0] + hd * math.sin(fore_abs), wrist[1] + hd * math.cos(fore_abs))
    foot_len = LENGTHS["foot_length"] * h
    heel = (-0.25 * foot_len, 0.0)
    toe = (0.75 * foot_len, 0.0)
    # hip flexion follows from the trunk and thigh: the trunk tipped forward of the thigh
    hip_flex_actual = math.degrees(trunk_abs - thigh_abs)
    lo, hi = -_limit("hip", "extension"), _limit("hip", "flexion")
    if not lo <= hip_flex_actual <= hi:
        warnings.append(
            f"hip flexion (trunk to thigh) = {hip_flex_actual:.0f}° is outside the typical "
            f"range {lo:g}° to {hi:g}°"
        )

    def along(p: tuple[float, float], q: tuple[float, float], f: float) -> tuple[float, float]:
        return (p[0] + f * (q[0] - p[0]), p[1] + f * (q[1] - p[1]))

    parts = [  # (name, mass fraction, count, CoM point)
        ("foot", SEGMENTS["foot"].mass, 2, along(heel, toe, 0.5)),
        ("leg", SEGMENTS["leg"].mass, 2, along(knee, ankle, SEGMENTS["leg"].com_prox)),
        ("thigh", SEGMENTS["thigh"].mass, 2, along(hip, knee, SEGMENTS["thigh"].com_prox)),
        ("trunk", SEGMENTS["trunk"].mass, 1, along(hip, shoulder, SEGMENTS["trunk"].com_prox)),
        # Winter: head-neck CoM at the ear canal; approximated at eye height (0.936 H) along the
        # shoulder-vertex line (documented in docs/verification/d4-body.md)
        ("head_neck", SEGMENTS["head_neck"].mass, 1, along(shoulder, vertex, _EAR_FRACTION)),
        (
            "upper_arm",
            SEGMENTS["upper_arm"].mass,
            2,
            along(shoulder, elbow, SEGMENTS["upper_arm"].com_prox),
        ),
        ("forearm", SEGMENTS["forearm"].mass, 2, along(elbow, wrist, SEGMENTS["forearm"].com_prox)),
        ("hand", SEGMENTS["hand"].mass, 2, along(wrist, tip, SEGMENTS["hand"].com_prox)),
    ]
    tm = sum(f * n for _, f, n, _ in parts)
    cx = sum(f * n * p[0] for _, f, n, p in parts) / tm
    cz = sum(f * n * p[1] for _, f, n, p in parts) / tm
    inside = heel[0] <= cx <= toe[0]
    return {
        "height_m": h,
        "mass_kg": mass_kg,
        "angles_deg": a,
        "hip_flexion_deg": round(hip_flex_actual, 2),
        "joints": {
            "heel": _pt(*heel),
            "toe": _pt(*toe),
            "ankle": _pt(*ankle),
            "knee": _pt(*knee),
            "hip": _pt(*hip),
            "shoulder": _pt(*shoulder),
            "vertex": _pt(*vertex),
            "elbow": _pt(*elbow),
            "wrist": _pt(*wrist),
            "fingertip": _pt(*tip),
        },
        "com_m": _pt(cx, cz),
        "com_height_fraction": round(cz / h, 4),
        "com_over_foot": inside,
        "mass_fraction_modelled": round(tm, 4),
        "warnings": warnings,
        "sources": [SOURCES["winter-dempster"], SOURCES["drillis-contini"], SOURCES["aaos-1965"]],
        "note": NOTE,
    }


def reach(height_m: float, samples: int = 13) -> dict[str, Any]:
    """Sagittal reach envelope of the fingertip about the shoulder over the typical shoulder
    flexion and elbow flexion ranges (planar two-link arm plus the hand)."""
    if not (math.isfinite(height_m) and 1.0 <= height_m <= 2.3):
        raise BodyError("height_m must be between 1.0 and 2.3 m")
    samples = max(3, min(int(samples), 41))
    h = height_m
    ua, fa, hd = (LENGTHS[k] * h for k in ("upper_arm", "forearm", "hand"))
    lo, hi = POSE_LIMITS["shoulder_flexion"]
    elo, ehi = POSE_LIMITS["elbow_flexion"]
    pts = []
    for i in range(samples):
        s = math.radians(lo + (hi - lo) * i / (samples - 1))
        for j in range(samples):
            e = math.radians(elo + (ehi - elo) * j / (samples - 1))
            # shoulder flexion 0 = arm down; x forward, z up, origin at the shoulder
            ax, az = ua * math.sin(s), -ua * math.cos(s)
            fx, fz = (fa + hd) * math.sin(s + e), -(fa + hd) * math.cos(s + e)
            pts.append(_pt(ax + fx, az + fz))
    max_reach = ua + fa + hd
    return {
        "height_m": h,
        "max_reach_m": round(max_reach, 4),
        "min_reach_m": round(
            math.sqrt(
                max(0.0, ua**2 + (fa + hd) ** 2 + 2 * ua * (fa + hd) * math.cos(math.radians(ehi)))
            ),
            4,
        ),
        "forward_reach_at_shoulder_height_m": round(max_reach, 4),
        "overhead_fingertip_height_m": round(HEIGHTS["shoulder"] * h + max_reach, 4),
        "points": pts,
        "shoulder_flexion_range_deg": [lo, hi],
        "elbow_flexion_range_deg": [elo, ehi],
        "sources": [SOURCES["drillis-contini"], SOURCES["aaos-1965"]],
        "note": NOTE,
    }


def shoulder_load(
    height_m: float, mass_kg: float, payload_kg: float = 0.0, shoulder_flexion_deg: float = 90.0
) -> dict[str, Any]:
    """Static shoulder moment of a straight arm (elbow extended) held at a flexion angle, with a
    payload in the hand (at the hand's centre of mass). Gravity moment only; no dynamics."""
    _check_size(height_m, mass_kg)
    if not (math.isfinite(payload_kg) and 0 <= payload_kg <= 100):
        raise BodyError("payload_kg must be between 0 and 100 kg")
    warn = check_pose({"shoulder_flexion": shoulder_flexion_deg})
    h = height_m
    ua, fa, hd = (LENGTHS[k] * h for k in ("upper_arm", "forearm", "hand"))
    lever = math.sin(math.radians(shoulder_flexion_deg))  # horizontal distance factor
    parts = [
        ("upper_arm", SEGMENTS["upper_arm"].mass * mass_kg, SEGMENTS["upper_arm"].com_prox * ua),
        ("forearm", SEGMENTS["forearm"].mass * mass_kg, ua + SEGMENTS["forearm"].com_prox * fa),
        ("hand", SEGMENTS["hand"].mass * mass_kg, ua + fa + SEGMENTS["hand"].com_prox * hd),
        ("payload", payload_kg, ua + fa + SEGMENTS["hand"].com_prox * hd),
    ]
    rows = [
        {
            "part": n,
            "mass_kg": round(m, 4),
            "distance_m": round(d, 4),
            "moment_nm": round(G * m * d * lever, 3),
        }
        for n, m, d in parts
    ]
    total = G * sum(m * d for _, m, d in parts) * lever
    return {
        "height_m": h,
        "mass_kg": mass_kg,
        "payload_kg": payload_kg,
        "shoulder_flexion_deg": shoulder_flexion_deg,
        "shoulder_moment_nm": round(total, 3),
        "parts": rows,
        "warnings": warn,
        "sources": [SOURCES["winter-dempster"], SOURCES["drillis-contini"]],
        "note": NOTE + " Static gravity moment only: no muscle forces, no dynamics.",
    }


def composite_com(parts: list[tuple[float, float, float]]) -> float:
    """CoM (distance from the composite's proximal end) of segments in a chain: each part is
    (mass fraction, start offset from the proximal end, CoM offset within the part)."""
    m = sum(p[0] for p in parts)
    return sum(p[0] * (p[1] + p[2]) for p in parts) / m
