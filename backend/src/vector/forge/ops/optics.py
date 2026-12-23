"""Ray tracing of near-eye display optics with Optiland (Directive #6 M6).

The system is traced from the eye to the display, as is usual for eyepieces: parallel light (or
light converging to the virtual image) leaves the eye pupil and lands on the display. A sharp,
undistorted system lands every direction (tan x, tan y) at one point proportional to it.
"""

from __future__ import annotations

import math
from typing import Any

from vector.forge.catalog import JobContext, Operation, OperationError
from vector.headset.optics_spec import GLASSES, OpticsSpec, see_through, simple_fov

WAVES = ((0.4861, 0.2), (0.5461, 1.0), (0.6563, 0.35))  # µm, weight (rough eye response)
MAIN = 0.5461
FACE_MM = 5.0  # the brow lies about this far ahead of the eye pupil


class System:
    """An Optiland lens and the frame of its display (origin, unit x, unit y)."""

    def __init__(self, s: OpticsSpec, shape: tuple[float, ...] = (0.0, 0.0, 0.0)) -> None:
        import numpy as np
        from optiland.optic import Optic

        self.s, self.np = s, np
        self.o = Optic()
        self.clear: list[float] = []  # clear radius per surface after the pupil, inf = none
        self.solid: list[int] = []  # surfaces drawn as optics
        self.count = 0
        self.focus = 0.0
        self._add(z=-math.inf)
        self._add(z=0.0, is_stop=True)
        getattr(self, f"_{s.kind}")(shape)
        self.o.set_aperture("EPD", s.pupil_mm)
        self.o.fields.set_type("angle")
        self.o.fields.add(y=0)
        self.o.wavelengths.add(MAIN, is_primary=True)

    def _add(self, **k: Any) -> None:
        # nothing passes ``thickness``: every surface has its own place
        self.o.surfaces.add(index=self.count, **k)
        self.count += 1
        if self.count > 2:
            self.clear.append(math.inf)

    def _glass(self, name: str) -> Any:
        from optiland.materials import AbbeMaterial

        n, v, _ = GLASSES[name]
        return AbbeMaterial(n, v, model="buchdahl")

    def _screen(self, y: float, z: float, tilt: float) -> None:
        """Display centred at (0, y, z); ``tilt`` is the angle of its normal from the z axis."""
        np = self.np
        self._add(y=y, z=z, rx=tilt)
        self.origin = np.array([0.0, y, z])
        self.ux = np.array([1.0, 0, 0])
        self.uy = np.array([0.0, math.cos(tilt), math.sin(tilt)])

    # ---- the designs

    def _lens(self, c1: float, c2: float, k1: float, k2: float) -> None:
        s = self.s
        half = s.lens_mm / 2

        def sag(c: float, k: float) -> float:
            root = 1 - (1 + k) * c * c * half * half
            if root <= 0.02:
                raise OperationError("invalid_input", "the lens is too wide for its curvature")
            return c * half * half / (1 + math.sqrt(root))

        thick = max(1.0, sag(c1, k1) - sag(c2, k2) + 1.0)  # 1 mm at the edge
        z = s.eye_relief_mm
        self._add(z=z, radius=1 / c1 if c1 else math.inf, conic=k1, material=self._glass(s.glass))
        self._add(z=z + thick, radius=1 / c2 if c2 else math.inf, conic=k2)
        self.clear = [half, half]
        self.solid = [2, 3]
        self.thick = thick
        n = GLASSES[s.glass][0]
        power = (n - 1) * (c1 - c2 + (n - 1) * thick * c1 * c2 / n)
        self.f = 1 / power
        back = self.f * (1 - (n - 1) * thick * c1 / n)
        # the virtual image at a distance: the display moves in by f²/d
        self.focus = z + thick + back - self.f**2 / (1000 * s.image_m)
        self._screen(0.0, self.focus, 0.0)

    def _split(self, bend: float, k1: float, k2: float) -> None:
        """Curvatures for the wanted focal length; bend −1: flat to the eye, 1: flat behind."""
        n = GLASSES[self.s.glass][0]
        total = 1 / self.s.focal_mm / (n - 1)
        for _ in range(12):  # the thickness changes the power a little
            c1, c2 = total * (1 + bend) / 2, -total * (1 - bend) / 2
            self.count, keep = 2, self.o.surfaces._surfaces[:2]
            self.o.surfaces._surfaces[:] = keep
            self._lens(c1, c2, k1, k2)
            total *= self.f / self.s.focal_mm
            if abs(self.f / self.s.focal_mm - 1) < 1e-9:
                break

    def _singlet(self, _shape: tuple[float, ...]) -> None:
        self._split(0.0, 0.0, 0.0)

    def _aspheric(self, shape: tuple[float, ...]) -> None:
        self._split(*shape)

    def _eyepiece(self, _shape: tuple[float, ...]) -> None:
        """Erfle eyepiece (US patent 1,479,229) scaled to the focal length."""
        from optiland.materials import Material

        rows = [
            (269.0, 25.1, "L-BSL7"),
            (-125.9, 36.5, None),
            (93.6, 18.5, "N-BAK2"),
            (-93.6, 4.1, "N-F2"),
            (2550.0, 0.19, None),
            (93.6, 18.5, "N-BAK2"),
            (-93.6, 4.1, "N-F2"),
            (2550.0, 0.0, None),
        ]
        k = self.s.focal_mm / 79.68781
        z = self.s.eye_relief_mm
        for i, (r, t, m) in enumerate(rows):
            extra = {"material": Material(m)} if m else {}
            self._add(z=z, radius=r * k, **extra)
            self.solid.append(i + 2)
            z += t * k
        self.clear = [min(self.s.lens_mm / 2, 0.99 * abs(r) * k) for r, _, _ in rows]
        self.f = self.s.focal_mm
        self.focus = z + self._back(z) - self.f**2 / (1000 * self.s.image_m)
        self._screen(0.0, self.focus, 0.0)

    def _back(self, z: float) -> float:
        """Paraxial distance from the last surface to the focus, found with a ray near the axis."""
        np = self.np
        probe = z + 1.0
        self._screen(0.0, probe, 0.0)
        self.o.set_aperture("EPD", 1.0)
        y = 1e-3
        out = self._run(np.array([0.0]), np.array([y]), np.zeros(1), np.zeros(1), MAIN)
        d = float(out.M[0] / out.N[0])
        self.o.surfaces._surfaces.pop()
        self.count -= 1
        self.clear.pop()
        return 1.0 - float(out.y[0]) / d

    def _birdbath(self, _shape: tuple[float, ...]) -> None:
        """Splitter at 45°, a concave mirror ahead; the display hangs above and looks down."""
        s = self.s
        half = s.lens_mm / 2
        # the splitter must reach half the beam above and below the axis
        z = s.eye_relief_mm + half
        ahead = 0.62 * half + 1.0
        path = s.focal_mm - s.focal_mm**2 / (1000 * s.image_m)
        down = path - ahead
        if down < 0.8 * half:
            raise OperationError(
                "invalid_input",
                f"the display would sit inside the splitter: the focal length must be at least "
                f"{ahead + 0.8 * half:.0f} mm for a {s.lens_mm:g} mm mirror",
            )
        self._add(z=z + ahead, radius=-2 * s.focal_mm, material="mirror")
        self._add(z=z, rx=-math.pi / 4, material="mirror")
        self.clear = [half, half * 1.45]
        self.solid = [2, 3]
        self.f = s.focal_mm
        self._screen(down, z, math.pi / 2)

    def _combiner(self, _shape: tuple[float, ...]) -> None:
        """One tilted spherical mirror ahead of the eye; the display sits above the view."""
        s = self.s
        t = math.radians(s.tilt_deg)
        # focal lengths of a tilted sphere: r·cos(t)/2 in the plane of the tilt, r/(2 cos t) across
        r = 2 * s.focal_mm * 2 / (math.cos(t) + 1 / math.cos(t))
        z = s.eye_relief_mm
        self._add(z=z, radius=-r, rx=t, material="mirror")
        self.clear = [s.lens_mm / 2]
        self.solid = [2]
        self.f = s.focal_mm
        d = self.f - self.f**2 / (1000 * s.image_m)
        self._screen(d * math.sin(2 * t), z - d * math.cos(2 * t), 2 * t)

    # ---- rays

    def _run(self, x: Any, y: Any, tx: Any, ty: Any, wave: float) -> Any:
        from optiland.rays import RealRays

        np = self.np
        n = 1 / np.sqrt(1 + tx**2 + ty**2)
        one = np.ones_like(x)
        rays = RealRays(x, y, -one, tx * n, ty * n, n, one, one * wave)
        # start on the pupil plane itself
        rays.x, rays.y, rays.z = rays.x - tx, rays.y - ty, rays.z
        return self.o.surfaces.trace(rays)

    def shoot(self, x: Any, y: Any, tx: Any, ty: Any, wave: float = MAIN) -> dict[str, Any]:
        """Rays from pupil points towards directions, all arrays of one shape. ``ok``: inside every
        clear aperture. Directions are those of the virtual image seen from the pupil centre."""
        np = self.np
        x, y, tx, ty = (np.ravel(a).astype(float) for a in np.broadcast_arrays(x, y, tx, ty))
        far = 1000 * self.s.image_m
        # light seems to come from the virtual image: a ray from (x, y) towards that point
        out = self._run(x, y, tx - x / far, ty - y / far, _visible(wave))
        px, py, pz = (np.asarray(getattr(self.o.surfaces, a)) for a in "xyz")
        ok = np.isfinite(out.x) & np.isfinite(out.y) & np.isfinite(out.z)
        for i, c in enumerate(self.clear):
            if math.isfinite(c):
                srf = self.o.surfaces._surfaces[i + 2]
                off = np.hypot(px[i + 2], self._local(srf, py[i + 2], pz[i + 2]))
                ok &= off <= c
        d = np.stack([px[-1], py[-1], pz[-1]], -1) - self.origin
        return {"u": d @ self.ux, "v": d @ self.uy, "ok": ok, "path": (px, py, pz)}

    def _local(self, srf: Any, y: Any, z: Any) -> Any:
        """Height on a tilted surface measured along it."""
        g = srf.geometry.cs
        a = float(self.np.squeeze(g.rx))
        y0, z0 = float(self.np.squeeze(g.y)), float(self.np.squeeze(g.z))
        return (y - y0) * math.cos(a) + (z - z0) * math.sin(a)


def _visible(w: float) -> float:
    if not 0.4 <= w <= 0.75:
        raise OperationError("invalid_input", "wavelength outside the visible range")
    return w


def disk(np: Any, radius: float, rings: int) -> tuple[Any, Any]:
    """Points spread evenly over a pupil."""
    k = 3 * rings * (rings + 1) + 1
    i = np.arange(k) + 0.5
    r, a = radius * np.sqrt(i / k), math.pi * (1 + math.sqrt(5)) * i
    return r * np.cos(a), r * np.sin(a)


def _spots(sy: System, tx: Any, ty: Any, rings: int = 4, colours: bool = True) -> dict[str, Any]:
    """Spot of each direction: centre, RMS radius and share of the pupil that gets through."""
    np = sy.np
    dx, dy = disk(np, sy.s.pupil_mm / 2, rings)
    m = len(tx)
    waves = WAVES if colours else ((MAIN, 1.0),)
    us, vs, oks, ws = [], [], [], []
    for w, weight in waves:
        r = sy.shoot(dx[:, None], dy[:, None], tx[None], ty[None], w)
        ok = r["ok"].reshape(len(dx), m)
        us.append(np.where(ok, r["u"].reshape(len(dx), m), 0.0))
        vs.append(np.where(ok, r["v"].reshape(len(dx), m), 0.0))
        oks.append(ok)
        ws.append(ok * weight)
    u, v, w = np.concatenate(us), np.concatenate(vs), np.concatenate(ws)
    tot = np.maximum(w.sum(0), 1e-12)
    cu, cv = (u * w).sum(0) / tot, (v * w).sum(0) / tot
    rms = np.sqrt((w * ((u - cu) ** 2 + (v - cv) ** 2)).sum(0) / tot)
    colour = np.zeros(m)
    if colours:
        mean = [
            ((a * o).sum(0) / np.maximum(o.sum(0), 1), (b * o).sum(0) / np.maximum(o.sum(0), 1))
            for a, b, o in zip(us, vs, oks, strict=True)
        ]
        colour = np.hypot(mean[0][0] - mean[-1][0], mean[0][1] - mean[-1][1])
    return {"u": cu, "v": cv, "rms": rms, "through": np.mean(oks, (0, 1)), "colour": colour,
            "all": (u, v, w)}  # fmt: skip


def _optimise(s: OpticsSpec) -> tuple[float, ...]:
    """Bend and conics of a single lens for the smallest spots over the field."""
    import numpy as np
    from scipy.optimize import least_squares

    half = min(math.hypot(s.display_w_mm, s.display_h_mm) / 2 / s.focal_mm, 1.2)
    ty = half * np.array([0.0, 0.35, 0.6, 0.8])

    def cost(p: Any) -> Any:
        try:
            r = _spots(System(s, tuple(float(x) for x in p)), 0 * ty, ty, 2, colours=False)
        except OperationError:
            return np.full(4, 50.0)
        return np.where(r["through"] > 0.3, r["rms"] / s.focal_mm * 1000, 50.0)

    runs = [
        least_squares(cost, [bend, -1.0, -1.0], bounds=([-1, -8, -8], [1, 1, 1]),
                      diff_step=1e-4, max_nfev=25)
        for bend in (-0.6, 0.0)
    ]  # fmt: skip
    return tuple(float(x) for x in min(runs, key=lambda r: float(r.cost)).x)


def _edge(sy: System, across: bool, target: float) -> tuple[float, bool]:
    """tan of the direction whose middle ray lands ``target`` mm from the display centre. When the
    optics cut the view before that: the last direction that still gets through, and False."""
    np = sy.np
    t = np.linspace(0, 2.2, 221)
    out = []
    for sign in (1, -1):
        r = sy.shoot(0.0, 0.0, sign * t if across else 0 * t, 0 * t if across else sign * t)
        pos = r["u"] if across else r["v"]
        if sign == 1 and pos[1] * target < 0:
            continue  # this side of the display is seen the other way
        pos = np.abs(pos)
        # the landing point must keep moving outwards
        good = r["ok"] & np.concatenate([[True], np.diff(pos) > 0])
        stop = len(t) if good.all() else int(np.argmin(good))
        full = bool(pos[stop - 1] >= abs(target))
        out.append((sign * float(np.interp(abs(target), pos[:stop], t[:stop])), full))
        break
    return out[0] if out else (0.0, False)


def analyse(s: OpticsSpec) -> dict[str, Any]:
    import numpy as np

    shape = _optimise(s) if s.kind == "aspheric" else (0.0, 0.0, 0.0)
    sy = System(s, shape)
    f = sy.f
    # scale and sign near the axis: mm on the display per unit of tan
    e = 1e-3
    near = sy.shoot(0.0, 0.0, np.array([e, -e, 0, 0]), np.array([0, 0, e, -e]))
    sx = float(near["u"][0] - near["u"][1]) / (2 * e)
    sv = float(near["v"][2] - near["v"][3]) / (2 * e)
    # a display inside the focus by f²/d, seen from the pupil e in front of the lens
    want = f - f * f / (1000 * s.image_m) * (1 - s.eye_relief_mm / f)
    if s.kind == "birdbath":
        want = f - f * f / (1000 * s.image_m) * (1 - (s.eye_relief_mm + 0.81 * s.lens_mm + 1) / f)
    wants = (want, want)
    if (
        s.kind == "combiner"
    ):  # a tilted sphere has two focal lengths; the display stands at one place
        c = math.cos(math.radians(s.tilt_deg))
        ball, away = 4 * f / (c + 1 / c), f - f * f / (1000 * s.image_m)
        gap = s.eye_relief_mm
        wants = (
            gap + away - gap * away * 2 * c / ball,
            gap + away - gap * away * 2 / (ball * c),
        )
    ends = {
        "right": _edge(sy, True, math.copysign(s.display_w_mm / 2, sx)),
        "left": _edge(sy, True, -math.copysign(s.display_w_mm / 2, sx)),
        "up": _edge(sy, False, math.copysign(s.display_h_mm / 2, sv)),
        "down": _edge(sy, False, -math.copysign(s.display_h_mm / 2, sv)),
    }
    cut = [k for k, v in ends.items() if not v[1]]
    lim = {k: v[0] for k, v in ends.items()}
    if min(abs(v) for v in lim.values()) < 1e-3:
        raise OperationError("invalid_input", "no light from the display reaches the eye")
    fov_h = math.degrees(math.atan(abs(lim["right"])) + math.atan(abs(lim["left"])))
    fov_v = math.degrees(math.atan(abs(lim["up"])) + math.atan(abs(lim["down"])))
    pitch = s.display_w_mm / s.pixels_w

    # sharpness along the half diagonal
    n = 9
    q = np.linspace(0, 1, n)
    spot = _spots(sy, q * lim["right"], q * lim["up"])
    ang = np.degrees(np.arctan(np.hypot(q * lim["right"], q * lim["up"])))
    # what one pixel and the spot span for the eye, arc minutes
    pixel = math.degrees(math.atan(pitch / f)) * 60
    blur = np.degrees(np.arctan(2 * spot["rms"] / f)) * 60
    ny = 1 / (2 * pitch)
    _, v, w = spot["all"]
    wave = np.exp(2j * math.pi * ny * (v - spot["v"]))
    mtf = np.abs((w * wave).sum(0) / np.maximum(w.sum(0), 1e-12))

    # distortion: where a square grid of directions lands
    g = np.linspace(-1, 1, 11)
    gx = np.where(g < 0, -g * lim["left"], g * lim["right"])
    gy = np.where(g < 0, -g * lim["down"], g * lim["up"])
    tx, ty = np.meshgrid(gx, gy)
    land = sy.shoot(0.0, 0.0, tx, ty)
    lu, lv = land["u"].reshape(tx.shape), land["v"].reshape(tx.shape)
    # one scale for both directions: a combiner that stretches the picture shows it here
    scale = math.sqrt(abs(sx * sv))
    want_u, want_v = math.copysign(scale, sx) * tx, math.copysign(scale, sv) * ty
    reach = np.hypot(want_u, want_v)
    err = np.hypot(lu - want_u, lv - want_v)
    seen = np.isfinite(err)
    per = np.where(reach > 0, reach, np.inf)
    corner = float(np.max(np.where(seen & (reach > 0.98 * np.max(reach)), err / per, 0.0)))
    radial = (np.hypot(lu, lv) - reach) / per
    worst = float(radial.flat[int(np.nanargmax(np.where(seen, np.abs(radial), -1)))])
    # correction in software: a fifth-order polynomial of the direction gives the display position
    a, b = tx[seen], ty[seen]
    base = np.stack([a**i * b**j for i in range(6) for j in range(6 - i)], -1)
    left = []
    for pos in (lu[seen], lv[seen]):
        c = np.linalg.lstsq(base, pos, rcond=None)[0]
        left.append(base @ c - pos)
    after = float(np.max(np.hypot(*left))) / pitch

    # eyebox: the eye moves, how much of its pupil still gets light from the middle and the corners
    span = max(4.0, min(s.lens_mm, 40.0)) / 2 + 4
    ex = np.linspace(-span, span, 33)
    dx, dy = disk(np, s.pupil_mm / 2, 2)
    fx = np.array([0, lim["right"], lim["left"], lim["right"], lim["left"]]) * 0.9
    fy = np.array([0, lim["up"], lim["up"], lim["down"], lim["down"]]) * 0.9
    axx, axy = np.meshgrid(ex, ex)
    ray = sy.shoot(
        (axx.ravel()[:, None, None] + dx[None, :, None]),
        (axy.ravel()[:, None, None] + dy[None, :, None]),
        fx[None, None],
        fy[None, None],
    )
    on = ray["ok"] & (np.abs(ray["u"]) <= s.display_w_mm / 2) & (
        np.abs(ray["v"]) <= s.display_h_mm / 2)  # fmt: skip
    share = on.reshape(axx.size, len(dx), 5).mean(1)
    middle, corners = share[:, 0], share.min(1)
    box = corners.reshape(axx.shape)
    mid = len(ex) // 2
    wide, high = _run_length(ex, box[mid] >= 0.5), _run_length(ex, box[:, mid] >= 0.5)
    # swim: how far the picture shifts when the eye moves 2 mm sideways
    sw = sy.shoot(np.array([0.0, 2.0]), 0.0, 0.7 * lim["right"], 0.0)
    swim = abs(float(sw["u"][1] - sw["u"][0])) / f

    light, outside = see_through(s)
    shown = light * s.display_nits
    behind = outside * s.ambient_nits
    # the drawing: rays in the vertical plane for five directions
    fans = []
    for part in (1.0, 0.5, 0.0, -0.5, -1.0):
        t = part * abs(lim["up"] if part > 0 else lim["down"])
        h = np.linspace(-0.5, 0.5, 5) * s.pupil_mm
        r = sy.shoot(0.0, h, 0.0, t)
        _, py, pz = r["path"]
        fans.append({"part": part, "rays": [
            [[float(pz[k, i]), float(py[k, i])] for k in range(1, len(pz))]
            for i in range(len(h)) if r["ok"][i]]})  # fmt: skip
    out: dict[str, Any] = {
        "kind": s.kind,
        "focal_mm": f,
        "focal_traced_mm": [abs(sx), abs(sv)],
        "fov_deg": {
            "horizontal": fov_h,
            "vertical": fov_v,
            "diagonal": 2 * float(ang[-1]),
            "without_distortion_h": simple_fov(s.display_w_mm, f),
        },
        "display_not_filled": cut,
        "pixels_per_degree": 60 / pixel,
        "pixel_arcmin": pixel,
        "field": {
            "angle_deg": ang,
            "blur_arcmin": blur,
            "contrast_nyquist": mtf,
            "colour_px": spot["colour"] / pitch,
            "through": spot["through"],
        },
        "distortion": {
            "corner_percent": 100 * corner if corner else None,
            "largest_radial_percent": 100 * worst,
            "stretch_percent": 100 * (abs(sx / sv) - 1),
            "after_correction_px": after,
            "grid_mm": np.stack([lu, lv], -1),
            "ideal_mm": np.stack([want_u, want_v], -1),
        },
        "eyebox": {
            "wide_mm": wide,
            "high_mm": high,
            "scanned_mm": 2 * span,
            "at_mm": ex,
            "corner_share": box,
            "middle_share": middle.reshape(axx.shape),
            "swim_deg_per_2mm": math.degrees(swim),
        },
        "light": {
            "display_share": light,
            "outside_share": outside,
            "to_eye_nits": shown,
            "contrast_ratio": (shown + behind) / behind if behind > 0 else None,
        },
        "screen": {
            "origin": sy.origin,
            "up": sy.uy,
            "w_mm": s.display_w_mm,
            "h_mm": s.display_h_mm,
        },
        "surfaces": _profiles(sy),
        "fans": fans,
        "eye_clearance_mm": _clearance(sy),
    }
    if s.kind in ("singlet", "aspheric"):
        n0 = GLASSES[s.glass]
        out["lens"] = {
            "bend": shape[0],
            "conics": list(shape[1:]),
            "radii_mm": [float(np.squeeze(x.geometry.radius)) for x in _body(sy)],
            "thickness_mm": sy.thick,
            "mass_g": _lens_volume(sy) * n0[2] / 1000,
        }
    half = s.display_h_mm / 2 * abs(float(sy.uy[2]))
    screen_z = float(sy.origin[2]) - half
    out["checks"] = [
        {
            "name": "focal length of rays near the axis",
            "status": "passed"
            if max(abs(abs(x) / w - 1) for x, w in zip((sx, sv), wants, strict=True)) < 0.02
            else "failed",
            "detail": f"{abs(sx):.3f} and {abs(sv):.3f} mm traced, "
            f"{wants[0]:.3f} and {wants[1]:.3f} mm expected",
        },
        {
            "name": "light from the middle reaches the eye",
            "status": "passed" if spot["through"][0] > 0.99 else "failed",
            "detail": f"{spot['through'][0]:.0%} of the pupil",
        },
        {
            "name": "the eye sees the whole picture from some place",
            "status": "passed" if min(wide, high) > 0 else "failed",
            "detail": f"eyebox {wide:.1f} × {high:.1f} mm",
        },
        {
            "name": "the display is clear of the face",
            "status": "passed" if screen_z >= FACE_MM else "failed",
            "detail": f"nearest edge {screen_z:.1f} mm ahead of the eye pupil",
        },
    ]
    out["verified"] = all(c["status"] == "passed" for c in out["checks"])
    return out


def _run_length(at: Any, good: Any) -> float:
    """Length of the unbroken run of good places around the middle."""
    mid = len(at) // 2
    if not good[mid]:
        return 0.0
    i = j = mid
    while i > 0 and good[i - 1]:
        i -= 1
    while j < len(at) - 1 and good[j + 1]:
        j += 1
    return float(at[j] - at[i])


def _body(sy: System) -> list[Any]:
    return [sy.o.surfaces._surfaces[i] for i in sy.solid]


def _profiles(sy: System) -> list[list[list[float]]]:
    """Section of every optical surface in the vertical plane, (z, y) points."""
    np = sy.np
    out = []
    for i, srf in zip(sy.solid, _body(sy), strict=True):
        half = sy.clear[i - 2]
        y = np.linspace(-half, half, 41)
        sag = np.asarray(srf.geometry.sag(0 * y, y), float) * np.ones_like(y)
        a = float(np.squeeze(srf.geometry.cs.rx))
        y0, z0 = (float(np.squeeze(getattr(srf.geometry.cs, k))) for k in "yz")
        yy = y0 + y * math.cos(a) - sag * math.sin(a)
        zz = z0 + y * math.sin(a) + sag * math.cos(a)
        out.append(np.stack([zz, yy], -1).tolist())
    return out


def _clearance(sy: System) -> float:
    """Distance from the eye to the nearest part inside 30 mm of the line of sight."""
    half = sy.s.display_h_mm / 2
    ends = [(sy.origin + k * half * sy.uy)[[2, 1]].tolist() for k in (-1, 0, 1)]
    pts = [p for prof in [*_profiles(sy), ends] for p in prof if abs(p[1]) <= 30]
    return float(min(p[0] for p in pts))


def _lens_volume(sy: System) -> float:
    np = sy.np
    r = np.linspace(0, sy.s.lens_mm / 2, 400)
    a, b = (np.asarray(x.geometry.sag(0 * r, r), float) * np.ones_like(r) for x in _body(sy))
    h = sy.thick - a + b
    return float(np.sum((h[1:] * r[1:] + h[:-1] * r[:-1]) / 2 * np.diff(r)) * 2 * math.pi)


def _plain(x: Any) -> Any:
    import numpy as np

    if isinstance(x, dict):
        return {k: _plain(v) for k, v in x.items()}
    if isinstance(x, list | tuple):
        return [_plain(v) for v in x]
    if isinstance(x, np.ndarray):
        return _plain(x.tolist())
    if isinstance(x, np.generic):
        return _plain(x.item())
    if isinstance(x, float):
        return round(x, 6) if math.isfinite(x) else None
    return x


def op_optics(args: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
    from importlib.metadata import version

    try:
        spec = OpticsSpec.model_validate(args["optics"])
    except (KeyError, ValueError) as exc:
        raise OperationError("invalid_input", str(exc)[:1500]) from exc
    ctx.engines["optiland"] = version("optiland")
    result: dict[str, Any] = _plain(analyse(spec))
    return result


OPS = [
    Operation(
        "optics.display",
        op_optics,
        preload=("numpy", "scipy", "scipy.optimize", "optiland", "optiland.optic"),
        summary="near-eye display optics: ray tracing with Optiland",
    ),
]
