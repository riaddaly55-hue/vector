"""Parametric geometry generators: validated parameters in, a validated closed solid out.

Every generator checks its parameters, builds the solid (see :mod:`vector.reality.mesh`),
validates it as a closed outward 2-manifold of the expected genus and compares the mesh volume
with an independent analytic or exact-polygon value. Parameters are SI (metres, radians).

| type | solid | analytic check |
|---|---|---|
| ``spur_gear`` | involute teeth with a bore, extruded | polygon area × width (exact) |
| ``shaft`` | a cylinder with 45° end chamfers, revolved about local Z | π r² L − chamfer cones |
| ``box`` | a rectangular block | x · y · z |
| ``plate`` | chamfered rectangle with round holes, extruded | polygon area × thickness |

Boolean operations in 3D are not available (no geometry kernel, ADR-0025); holes are 2D
boolean subtraction inside a profile.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from vector.reality import gears as G
from vector.reality import mesh as M


class GeneratorError(ValueError):
    pass


@dataclass
class Generated:
    mesh: M.Mesh
    report: M.MeshReport
    analytic_volume_m3: float
    info: dict[str, Any]
    warnings: list[str]

    @property
    def volume_error(self) -> float:
        a = self.analytic_volume_m3
        return abs(self.report.volume_m3 - a) / a if a > 0 else math.inf


def _num(p: Mapping[str, Any], key: str, lo: float, hi: float) -> float:
    v = p.get(key)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
        raise GeneratorError(f"{key} must be a number")
    v = float(v)
    if not lo <= v <= hi:
        raise GeneratorError(f"{key} must be between {lo:g} and {hi:g}")
    return v


def _int(p: Mapping[str, Any], key: str, lo: int, hi: int) -> int:
    v = p.get(key)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or float(v) != int(v):
        raise GeneratorError(f"{key} must be a whole number")
    if not lo <= int(v) <= hi:
        raise GeneratorError(f"{key} must be between {lo} and {hi}")
    return int(v)


def _known(p: Mapping[str, Any], allowed: set[str]) -> None:
    extra = set(p) - allowed
    if extra:
        raise GeneratorError(f"unknown parameters: {', '.join(sorted(extra))}")


def _finish(mesh: M.Mesh, analytic: float, info: dict[str, Any], warnings: list[str]) -> Generated:
    report = M.validate(mesh)
    if not report.valid:
        raise GeneratorError("generated mesh is invalid: " + "; ".join(report.problems))
    return Generated(mesh, report, analytic, info, warnings)


def spur_gear(p: Mapping[str, Any]) -> Generated:
    _known(p, {"teeth", "module_m", "pressure_angle_rad", "face_width_m", "bore_m", "backlash_m"})
    spec = G.GearSpec(
        teeth=_int(p, "teeth", 6, 400),
        module_m=_num(p, "module_m", 0.0002, 0.05),
        pressure_angle_rad=_num(
            p, "pressure_angle_rad", math.radians(14.5) - 1e-9, math.radians(30) + 1e-9
        ),
        face_width_m=_num(p, "face_width_m", 1e-4, 0.5),
        bore_m=_num(p, "bore_m", 0.0, 2.0),
        backlash_m=_num(p, "backlash_m", 0.0, 0.01),
    )
    chk = G.check(spec)
    if chk.errors:
        raise GeneratorError("; ".join(chk.errors))
    prof = G.profile(spec)
    mesh = M.extrude(prof, spec.face_width_m)
    info: dict[str, Any] = {
        "spec": "ISO 21771 standard spur gear, x = 0",
        **G.dimensions(spec).as_dict(),
    }
    return _finish(mesh, prof.area() * spec.face_width_m, info, chk.warnings)


def shaft(p: Mapping[str, Any]) -> Generated:
    _known(p, {"diameter_m", "length_m", "chamfer_m", "segments"})
    d = _num(p, "diameter_m", 5e-4, 1.0)
    length = _num(p, "length_m", 1e-3, 5.0)
    c = _num(p, "chamfer_m", 0.0, d / 4) if "chamfer_m" in p else min(d * 0.08, 0.001)
    seg = _int(p, "segments", 12, 256) if "segments" in p else 48
    if 2 * c >= length:
        raise GeneratorError("chamfers longer than the shaft")
    r, h = d / 2, length / 2
    if c > 0:
        prof = [(0.0, -h), (r - c, -h), (r, -h + c), (r, h - c), (r - c, h), (0.0, h)]
    else:
        prof = [(0.0, -h), (r, -h), (r, h), (0.0, h)]
    mesh = M.revolve(prof, seg)
    # exact volume of the revolved polygon (Pappus on the polygon), and the analytic smooth one
    poly_area = M.signed_area(prof)
    centroid_r = 0.0
    for (r1, z1), (r2, z2) in zip(prof, prof[1:] + prof[:1], strict=True):
        cross = r1 * z2 - r2 * z1
        centroid_r += (r1 + r2) * cross
    centroid_r /= 6 * poly_area
    smooth = 2 * math.pi * centroid_r * poly_area
    polygon_factor = seg / (2 * math.pi) * math.sin(2 * math.pi / seg)  # inscribed n-gon area ratio
    info = {
        "diameter_m": d,
        "length_m": length,
        "chamfer_m": c,
        "segments": seg,
        "smooth_volume_m3": smooth,
    }
    # each cross-section is the inscribed n-gon of its circle, so the mesh volume is exactly the
    # smooth volume times the n-gon area ratio
    return _finish(mesh, smooth * polygon_factor, info, [])


def box(p: Mapping[str, Any]) -> Generated:
    _known(p, {"x_m", "y_m", "z_m"})
    x = _num(p, "x_m", 1e-4, 20.0)
    y = _num(p, "y_m", 1e-4, 20.0)
    z = _num(p, "z_m", 1e-4, 20.0)
    mesh = M.extrude(M.Profile(M.rectangle(x, y)), z)
    return _finish(mesh, x * y * z, {"x_m": x, "y_m": y, "z_m": z}, [])


def plate(p: Mapping[str, Any]) -> Generated:
    """A rectangular plate (local X width, local Y height) with corner chamfers and round holes."""
    _known(p, {"width_m", "height_m", "thickness_m", "chamfer_m", "holes"})
    w = _num(p, "width_m", 1e-3, 20.0)
    h = _num(p, "height_m", 1e-3, 20.0)
    t = _num(p, "thickness_m", 1e-4, 1.0)
    c = _num(p, "chamfer_m", 0.0, min(w, h) / 3) if "chamfer_m" in p else 0.0
    holes_raw = p.get("holes", [])
    if not isinstance(holes_raw, list) or len(holes_raw) > 64:
        raise GeneratorError("holes must be a list of at most 64 {x_m, y_m, d_m}")
    x0, y0 = -w / 2, -h / 2
    outer: list[M.Point] = (
        [
            (x0 + c, y0),
            (x0 + w - c, y0),
            (x0 + w, y0 + c),
            (x0 + w, y0 + h - c),
            (x0 + w - c, y0 + h),
            (x0 + c, y0 + h),
            (x0, y0 + h - c),
            (x0, y0 + c),
        ]
        if c > 0
        else list(M.rectangle(w, h))
    )
    holes: list[M.Ring] = []
    centres: list[tuple[float, float, float]] = []
    for i, hd in enumerate(holes_raw):
        if not isinstance(hd, dict) or set(hd) != {"x_m", "y_m", "d_m"}:
            raise GeneratorError(f"hole {i} must have exactly x_m, y_m and d_m")
        hx, hy, d = _num(hd, "x_m", -w, w), _num(hd, "y_m", -h, h), _num(hd, "d_m", 1e-4, min(w, h))
        if abs(hx) + d / 2 > w / 2 - 1e-4 or abs(hy) + d / 2 > h / 2 - 1e-4:
            raise GeneratorError(f"hole {i} breaks through the plate edge")
        for j, (ox, oy, od) in enumerate(centres):
            if math.hypot(hx - ox, hy - oy) < (d + od) / 2 + 1e-4:
                raise GeneratorError(f"holes {j} and {i} overlap")
        centres.append((hx, hy, d))
        holes.append(M.reverse(M.circle(d / 2, 40, hx, hy)))
    prof = M.Profile(tuple(outer), tuple(holes))
    mesh = M.extrude(prof, t)
    info = {"width_m": w, "height_m": h, "thickness_m": t, "holes": len(holes)}
    return _finish(mesh, prof.area() * t, info, [])


GENERATORS: dict[str, Callable[[Mapping[str, Any]], Generated]] = {
    "spur_gear": spur_gear,
    "shaft": shaft,
    "box": box,
    "plate": plate,
}


def generate(kind: str, params: Mapping[str, Any]) -> Generated:
    fn = GENERATORS.get(kind)
    if fn is None:
        raise GeneratorError(f"unknown generator {kind}")
    return fn(params)
