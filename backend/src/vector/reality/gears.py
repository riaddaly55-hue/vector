"""Involute spur gears: dimensions, exact tooth profiles and meshing checks (ISO 21771 terms).

A standard external spur gear (no profile shift, addendum coefficient 1, dedendum 1.25) of
module ``m``, tooth count ``z`` and pressure angle ``α`` has

* reference (pitch) radius ``r = m·z/2``, base radius ``r_b = r·cos α``;
* tip radius ``r_a = r + m`` and root radius ``r_f = r − 1.25·m``;
* reference tooth thickness ``s = π·m/2 − j/2``, where ``j`` is the circular backlash allowance
  removed from each gear.

The flank is the involute of the base circle. At radius ``ρ ≥ r_b`` its pressure angle is
``φ = arccos(r_b/ρ)`` and the half tooth-thickness angle is ``β(ρ) = s/(2r) + inv α − inv φ`` with
``inv φ = tan φ − φ``. The flank is sampled evenly in roll angle, so the polygon's chords lie
inside the material (the involute is convex) and can only make a tooth thinner, never thicker.
Below the base circle (when ``r_f < r_b``) the flank continues radially to the root circle: the
trochoidal root fillet a hob would cut is **not** modelled.

Meshing (:func:`analyse_pair`) is checked before a pair is called meshed: equal module and
pressure angle, a centre distance no smaller than ``m(z₁+z₂)/2`` (the operating pressure angle
follows from it), contact ratio, undercut risk, tip clearance, and a sampled 2D interference
sweep of the two actual tooth polygons over one tooth pitch of motion, which also measures the
flank clearance and so checks the phase and the speed ratio together.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from vector.reality import mesh as M

ADDENDUM = 1.0
DEDENDUM = 1.25
MIN_CONTACT_RATIO = 1.2
MIN_RIM_MODULES = 1.0  # rim thickness below the root, in modules: error below this
RIM_WARN_MODULES = 2.5  # ... warning below this


def inv(phi: float) -> float:
    return math.tan(phi) - phi


@dataclass(frozen=True)
class GearSpec:
    teeth: int
    module_m: float  # metres
    pressure_angle_rad: float
    face_width_m: float
    bore_m: float = 0.0  # diameter; 0 = solid
    backlash_m: float = 0.0  # circular backlash allowance at the reference circle
    flank_samples: int = 14
    tip_samples: int = 3
    root_samples: int = 5
    bore_samples: int = 48


@dataclass(frozen=True)
class GearDims:
    pitch_radius: float
    base_radius: float
    tip_radius: float
    root_radius: float
    circular_pitch: float
    base_pitch: float
    tooth_thickness: float
    tip_half_angle: float
    tip_land: float
    min_teeth_no_undercut: int

    def as_dict(self) -> dict[str, float | int]:
        return {
            "pitch_diameter_m": 2 * self.pitch_radius,
            "base_diameter_m": 2 * self.base_radius,
            "tip_diameter_m": 2 * self.tip_radius,
            "root_diameter_m": 2 * self.root_radius,
            "circular_pitch_m": self.circular_pitch,
            "base_pitch_m": self.base_pitch,
            "tooth_thickness_m": self.tooth_thickness,
            "tip_land_m": self.tip_land,
            "min_teeth_without_undercut": self.min_teeth_no_undercut,
        }


def _beta(g: GearSpec, r: float, rb: float, rho: float) -> float:
    s = math.pi * g.module_m / 2 - g.backlash_m / 2
    phi = math.acos(min(1.0, rb / rho))
    return s / (2 * r) + inv(g.pressure_angle_rad) - inv(phi)


def dimensions(g: GearSpec) -> GearDims:
    m, z, a = g.module_m, g.teeth, g.pressure_angle_rad
    r = m * z / 2
    rb = r * math.cos(a)
    ra = r + ADDENDUM * m
    rf = r - DEDENDUM * m
    beta_a = _beta(g, r, rb, ra)
    return GearDims(
        pitch_radius=r,
        base_radius=rb,
        tip_radius=ra,
        root_radius=rf,
        circular_pitch=math.pi * m,
        base_pitch=math.pi * m * math.cos(a),
        tooth_thickness=math.pi * m / 2 - g.backlash_m / 2,
        tip_half_angle=beta_a,
        tip_land=2 * beta_a * ra,
        min_teeth_no_undercut=math.ceil(2 * ADDENDUM / math.sin(a) ** 2),
    )


@dataclass
class GearCheck:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def check(g: GearSpec) -> GearCheck:
    c = GearCheck()
    if not 6 <= g.teeth <= 400:
        c.errors.append("tooth count must be between 6 and 400")
    if not 0.0002 <= g.module_m <= 0.05:
        c.errors.append("module must be between 0.2 mm and 50 mm")
    if not math.radians(14.5) - 1e-9 <= g.pressure_angle_rad <= math.radians(30) + 1e-9:
        c.errors.append("pressure angle must be between 14.5° and 30°")
    if not g.face_width_m > 0 or g.face_width_m > 0.5:
        c.errors.append("face width must be positive and at most 500 mm")
    if g.backlash_m < 0 or g.backlash_m > 0.2 * g.module_m:
        c.errors.append("backlash allowance must be between 0 and 0.2 modules")
    if c.errors:
        return c
    d = dimensions(g)
    if d.tip_land <= 0.05 * g.module_m:
        c.errors.append("teeth would be pointed (tip land below 0.05 module)")
    if g.bore_m < 0:
        c.errors.append("bore cannot be negative")
    elif g.bore_m > 0:
        rim = d.root_radius - g.bore_m / 2
        if rim < MIN_RIM_MODULES * g.module_m:
            c.errors.append(
                f"bore too large: rim below the root is {rim * 1000:.2f} mm, "
                f"less than {MIN_RIM_MODULES:g} module"
            )
        elif rim < RIM_WARN_MODULES * g.module_m:
            c.warnings.append(f"thin rim ({rim / g.module_m:.1f} modules below the root)")
    if g.teeth < d.min_teeth_no_undercut:
        c.warnings.append(
            f"{g.teeth} teeth is below {d.min_teeth_no_undercut}, the minimum without undercut at "
            f"this pressure angle; a generated gear would be undercut, which this profile "
            f"(radial flank below the base circle) does not represent"
        )
    if g.face_width_m > 16 * g.module_m or g.face_width_m < 4 * g.module_m:
        c.warnings.append(
            f"face width {g.face_width_m / g.module_m:.1f} modules is outside the usual 6–12 range"
        )
    return c


def profile(g: GearSpec) -> M.Profile:
    """The gear body's cross-section: tooth outline (counter-clockwise) and the bore (clockwise).

    Tooth 0 is centred on the local +X axis.
    """
    d = dimensions(g)
    r, rb, ra, rf = d.pitch_radius, d.base_radius, d.tip_radius, d.root_radius
    z = g.teeth
    r_start = max(rb, rf)
    eps_lo = math.sqrt(max(0.0, (r_start / rb) ** 2 - 1))
    eps_hi = math.sqrt((ra / rb) ** 2 - 1)
    flank: list[tuple[float, float]] = []  # (rho, beta) from the root side up to the tip
    for k in range(g.flank_samples + 1):
        e = eps_lo + (eps_hi - eps_lo) * k / g.flank_samples
        rho = rb * math.sqrt(1 + e * e)
        flank.append((rho, _beta(g, r, rb, rho)))
    beta_root = flank[0][1]
    if rf < rb - 1e-12:
        flank.insert(0, (rf, beta_root))  # radial flank below the base circle
    pitch = 2 * math.pi / z
    pts: list[M.Point] = []

    def pol(rho: float, ang: float) -> None:
        pts.append((rho * math.cos(ang), rho * math.sin(ang)))

    beta_a = flank[-1][1]
    for t in range(z):
        c = t * pitch
        for rho, b in flank:
            pol(rho, c - b)
        for k in range(1, g.tip_samples):
            pol(ra, c - beta_a + 2 * beta_a * k / g.tip_samples)
        for rho, b in reversed(flank):
            pol(rho, c + b)
        a0, a1 = c + beta_root, c + pitch - beta_root
        for k in range(1, g.root_samples):
            pol(rf, a0 + (a1 - a0) * k / g.root_samples)
    holes: tuple[M.Ring, ...] = ()
    if g.bore_m > 0:
        holes = (M.reverse(M.circle(g.bore_m / 2, g.bore_samples)),)
    return M.Profile(outer=tuple(pts), holes=holes, star_shaped=True)


def body(g: GearSpec) -> M.Mesh:
    """The gear body as a closed solid, extruded along local Z and centred on its face width."""
    return M.extrude(profile(g), g.face_width_m)


# ---- a meshing pair -------------------------------------------------------------------------


def initial_phase(z2: int) -> float:
    """Rest angle of the driven gear, placed at +X from the driver.

    A tooth space then faces the driver's tooth 0.
    """
    return math.pi + math.pi / z2


def _rotate(ring: M.Ring, ang: float, dx: float = 0.0) -> list[M.Point]:
    c, s = math.cos(ang), math.sin(ang)
    return [(c * x - s * y + dx, s * x + c * y) for x, y in ring]


def _seg_dist(p: M.Point, a: M.Point, b: M.Point) -> float:
    ax, ay = b[0] - a[0], b[1] - a[1]
    L = ax * ax + ay * ay
    t = 0.0 if L == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * ax + (p[1] - a[1]) * ay) / L))
    return math.hypot(p[0] - a[0] - t * ax, p[1] - a[1] - t * ay)


@dataclass
class PairAnalysis:
    meshed: bool
    errors: list[str]
    warnings: list[str]
    values: dict[str, float | int | bool | str]

    def as_dict(self) -> dict[str, object]:
        return {
            "meshed": self.meshed,
            "errors": self.errors,
            "warnings": self.warnings,
            **self.values,
        }


def analyse_pair(
    g1: GearSpec, g2: GearSpec, centre_distance_m: float | None = None, *, samples: int = 24
) -> PairAnalysis:
    """Check that two external spur gears mesh correctly at the given centre distance."""
    errors: list[str] = []
    warnings: list[str] = []
    for name, g in (("primary", g1), ("secondary", g2)):
        c = check(g)
        errors += [f"{name} gear: {e}" for e in c.errors]
        warnings += [f"{name} gear: {w}" for w in c.warnings]
    if abs(g1.module_m - g2.module_m) > 1e-12:
        errors.append("the gears have different modules, so their teeth cannot mesh")
    if abs(g1.pressure_angle_rad - g2.pressure_angle_rad) > 1e-12:
        errors.append("the gears have different pressure angles, so their base pitches differ")
    if errors:
        return PairAnalysis(False, errors, warnings, {})
    m, alpha = g1.module_m, g1.pressure_angle_rad
    d1, d2 = dimensions(g1), dimensions(g2)
    a0 = m * (g1.teeth + g2.teeth) / 2
    a = a0 if centre_distance_m is None else centre_distance_m
    values: dict[str, float | int | bool | str] = {
        "ratio_driven_over_driver": -g1.teeth / g2.teeth,
        "speed_ratio_magnitude": g1.teeth / g2.teeth,
        "standard_centre_distance_m": a0,
        "centre_distance_m": a,
    }
    if a < a0 - 1e-9:
        errors.append(
            f"centre distance {a * 1000:.3f} mm is less than the standard {a0 * 1000:.3f} mm: "
            f"the teeth would interfere (profile shift is not supported)"
        )
        return PairAnalysis(False, errors, warnings, values)
    alpha_w = math.acos(a0 * math.cos(alpha) / a)
    eps = (
        math.sqrt(d1.tip_radius**2 - d1.base_radius**2)
        + math.sqrt(d2.tip_radius**2 - d2.base_radius**2)
        - a * math.sin(alpha_w)
    ) / (math.pi * m * math.cos(alpha))
    tip_clear_1 = a - d1.tip_radius - d2.root_radius
    tip_clear_2 = a - d2.tip_radius - d1.root_radius
    values.update(
        {
            "operating_pressure_angle_deg": math.degrees(alpha_w),
            "contact_ratio": eps,
            "tip_clearance_m": min(tip_clear_1, tip_clear_2),
            "expected_flank_clearance_m": (
                (g1.backlash_m + g2.backlash_m) / 2 * math.cos(alpha) / 2
                + (a - a0) * math.sin(alpha_w)
            ),
        }
    )
    if eps < 1.0:
        errors.append(f"contact ratio {eps:.3f} is below 1: motion would not be continuous")
    elif eps < MIN_CONTACT_RATIO:
        errors.append(f"contact ratio {eps:.3f} is below the minimum {MIN_CONTACT_RATIO}")
    if min(tip_clear_1, tip_clear_2) <= 0:
        errors.append("a tooth tip reaches the other gear's root circle")

    # sampled interference sweep over one pitch of the driver
    p1 = profile(g1).outer
    p2 = profile(g2).outer
    phase = initial_phase(g2.teeth)
    ratio = g1.teeth / g2.teeth
    min_clear = math.inf
    max_clear = 0.0
    overlaps = 0
    cell = m / 2
    margin = 0.25 * m
    for k in range(samples):
        q1 = 2 * math.pi / g1.teeth * k / samples
        q2 = phase - ratio * q1
        r1 = _rotate(p1, q1)
        r2 = _rotate(p2, q2, a)
        # only the lens where the two tip circles overlap can hold contact or interference
        n1 = [i for i, p in enumerate(r1) if math.hypot(p[0] - a, p[1]) <= d2.tip_radius + margin]
        n2 = [i for i, p in enumerate(r2) if math.hypot(p[0], p[1]) <= d1.tip_radius + margin]
        e1 = sorted({i % len(r1) for j in n1 for i in (j - 1, j)})
        e2 = sorted({i % len(r2) for j in n2 for i in (j - 1, j)})
        grid: dict[tuple[int, int], list[int]] = {}
        for j in e2:  # bucket the driven gear's edges by the cells their bounding boxes cover
            pa, pb = r2[j], r2[(j + 1) % len(r2)]
            for gx in range(
                math.floor(min(pa[0], pb[0]) / cell), math.floor(max(pa[0], pb[0]) / cell) + 1
            ):
                for gy in range(
                    math.floor(min(pa[1], pb[1]) / cell), math.floor(max(pa[1], pb[1]) / cell) + 1
                ):
                    grid.setdefault((gx, gy), []).append(j)

        def near(p: M.Point) -> set[int]:
            cx, cy = math.floor(p[0] / cell), math.floor(p[1] / cell)
            out: set[int] = set()
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    out.update(grid.get((cx + dx, cy + dy), ()))  # noqa: B023
            return out

        crossing = False
        local = math.inf
        for i in e1:
            a1, b1 = r1[i], r1[(i + 1) % len(r1)]
            cand = near(a1) | near(b1) | near(((a1[0] + b1[0]) / 2, (a1[1] + b1[1]) / 2))
            for j in cand:
                c2, e2b = r2[j], r2[(j + 1) % len(r2)]
                if M._segments_cross(a1, b1, c2, e2b):
                    crossing = True
                    break
                local = min(local, _seg_dist(a1, c2, e2b), _seg_dist(c2, a1, b1))
            if crossing:
                break
        # a vertex strictly inside the other outline without any crossing (touching cases)
        inside = not crossing and (
            any(M.point_in_ring(r2[j], r1) for j in n2[:: max(1, len(n2) // 8)])
            or any(M.point_in_ring(r1[i], r2) for i in n1[:: max(1, len(n1) // 8)])
        )
        if crossing or inside:
            overlaps += 1
            continue
        min_clear = min(min_clear, local)
        max_clear = max(max_clear, local)
    values.update(
        {
            "interference_samples": samples,
            "interference_positions": overlaps,
            "min_flank_clearance_m": min_clear if math.isfinite(min_clear) else 0.0,
            "max_flank_clearance_m": max_clear,
            "interference_method": (
                "2D polygon sweep over one tooth pitch of the driver: proper edge crossings and "
                "vertex containment of the sampled tooth outlines, with the driven gear at "
                "q2 = q2⁰ − (z1/z2)·q1"
            ),
        }
    )
    if overlaps:
        errors.append(f"the tooth outlines overlap at {overlaps} of {samples} sampled positions")
    return PairAnalysis(not errors, errors, warnings, values)
