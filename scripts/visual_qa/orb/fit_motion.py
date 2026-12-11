"""Fits the Orb's two motion fields to the reference clip's optical flow (analysis tool, not product code).

    python -I fit_motion.py <clip frames dir> <layers.npz> <out.json> [smoothing, default 0.1]

The clip shows two motion systems (measure_layers.py), so two smooth velocity fields are fitted by weighted
least squares to the clip's DIS flow (medium preset, as analyze.py), each over its own motion group, the
group's layer weights mapped into the clip and carried along the flow:

- inner group (core, filaments, circles): drift plus a swirl that varies with radius plus expansion,
      u = u0 - (w0 + w1 r) dy + k dx,   v = v0 + (w0 + w1 r) dx + k dy
- shell group (rings, ribs): tangential and radial velocity as piecewise-linear angular profiles with a
  radial slope, twelve nodes 30 deg apart (hat functions, so sharp changes along the limb do not ring),
      vt = sum_i (a0i + a1i (r - 0.85)) h_i(theta),   vr = sum_i b0i h_i(theta)  (b1i = 0)

The shell's node values are smoothed by a penalty on their periodic second difference (the slopes by a
tenth of it), weighted by `smoothing` times the mean diagonal of the normal equations. Unsmoothed, the nodes
next to the top tower alternate in sign (the clip's tower morphs into a filament there, which the flow reads
as motion), and over a 1.6 s stroke that would stretch the rim between them by 71 %. The product's fields
(frontend/src/orb/fields.ts) use 0.1: the stretch stays within 40 % and phase A's predicted west quadrant
moves by 0.1 px/s (-18.47 against -18.56 unsmoothed; the clip measures -19.46 on the same pixels). At 0.3 the
stretch falls to 31 % but the west quadrant drops to -18.0, which costs the renderer its margin on gate M-1.

Coordinates are in r95 units about the Orb's centre (the clip's frame-1 centroid), theta with y down (90 deg
is south), velocities in R/s, tangential positive = clockwise on screen. Weights are the group weight times
the clip's orange mask times its value; pixels past 1.2 R are left out, and vr is fitted inside the limb
(0.45-0.9 R) only.

Fits are made over phase A (frames 3-14), phase A-C (3-29) and phase D (30-39). The output also gives each
frame's speed against the A-C pattern (least-squares scale of the frame's flow onto the fitted field), the
predicted quadrant means of analyze2.py for each fit next to the clip's measured ones, and the r95 timeline.
"""

from __future__ import annotations

import glob
import json
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from measure_layers import ART, REF, art_to_frame, orange  # noqa: E402

FPS = 50 / 3
PHASES = {"A": (3, 14), "B": (15, 23), "C": (24, 29), "AC": (3, 29), "D": (30, 39)}
QUADRANTS = ((-45, 45), (45, 135), (135, 225), (225, 315))


SECTORS = 12  # angular nodes, 30 deg apart, starting east (0 deg) and turning clockwise on screen


def hats(c: np.ndarray, s: np.ndarray) -> list[np.ndarray]:
    """Periodic piecewise-linear angular basis: one hat per node, a partition of unity (no ringing)."""
    t = (np.degrees(np.arctan2(s, c)) + 360.0) % 360.0
    step = 360.0 / SECTORS
    out = []
    for i in range(SECTORS):
        d = np.abs(((t - i * step) + 180.0) % 360.0 - 180.0)
        out.append(np.clip(1.0 - d / step, 0.0, 1.0))
    return out


def shell_basis(dx: np.ndarray, dy: np.ndarray) -> list[np.ndarray]:
    r = np.hypot(dx, dy) + 1e-9
    t = hats(dx / r, dy / r)
    return t + [h * (r - 0.85) for h in t]


def shell_velocity(coef: dict, dx: np.ndarray, dy: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(u, v) in R/s of the shell field at normalised offsets (dx, dy)."""
    b = shell_basis(dx, dy)
    vt = sum(a * f for a, f in zip(coef["vt"], b))
    vr = sum(a * f for a, f in zip(coef["vr"], b))
    r = np.hypot(dx, dy) + 1e-9
    return (dx * vr - dy * vt) / r, (dy * vr + dx * vt) / r


def inner_velocity(coef: dict, dx: np.ndarray, dy: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    r = np.hypot(dx, dy)
    w = coef["w0"] + coef["w1"] * r
    return coef["u0"] - w * dy + coef["k"] * dx, coef["v0"] + w * dx + coef["k"] * dy


def main() -> int:
    src, npz, out_path = sys.argv[1], sys.argv[2], sys.argv[3]
    smoothing = float(sys.argv[4]) if len(sys.argv) > 4 else 0.1
    files = sorted(glob.glob(src + "/f*.png"))
    frames = [cv2.imread(f) for f in files]
    grays = [cv2.cvtColor(f, cv2.COLOR_BGR2GRAY) for f in frames]
    h, w = grays[0].shape
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    lay = np.load(npz)
    art = cv2.imread(str(ART))
    T = art_to_frame(art.max(axis=2).astype(np.float32) / 255.0, frames[0], "clip")
    shell_w = cv2.warpAffine(lay["shell_group"], T, (w, h), flags=cv2.INTER_AREA)
    inner_w = cv2.warpAffine(1.0 - lay["shell_group"], T, (w, h), flags=cv2.INTER_AREA)
    inner_w *= cv2.warpAffine(np.ones_like(lay["shell_group"]), T, (w, h), flags=cv2.INTER_AREA)
    cx, cy, R = REF
    dx, dy = (xx - cx) / R, (yy - cy) / R
    r = np.hypot(dx, dy) + 1e-9
    ang = (np.degrees(np.arctan2(dy, dx)) + 360) % 360
    sb = shell_basis(dx, dy)
    dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    per_frame = []
    for k in range(1, len(frames)):
        flow = dis.calc(grays[k - 1], grays[k], None)
        u = flow[..., 0] * FPS / R
        v = flow[..., 1] * FPS / R
        m, val = orange(frames[k - 1])
        keep = m * val * (r < 1.2)
        per_frame.append({"frame": k + 1, "u": u, "v": v, "ws": shell_w * keep, "wi": inner_w * keep * (r < 0.8), "m": m})
        mapx, mapy = xx - flow[..., 0], yy - flow[..., 1]
        shell_w = cv2.remap(shell_w, mapx, mapy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
        inner_w = cv2.remap(inner_w, mapx, mapy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)

    vt_of = lambda f: (-dy * f["u"] + dx * f["v"]) / r  # noqa: E731
    vr_of = lambda f: (dx * f["u"] + dy * f["v"]) / r  # noqa: E731

    def fit_shell(rows: list[dict]) -> dict:
        # vt over the whole shell; vr only inside the limb (0.45-0.9 R) and without radial slope: at the
        # silhouette's edge DIS reports outward flow that the clip's feature tracks (+0.016 R/s on the left
        # limb) and its shrinking r95 do not show, so it is not structural motion
        nb = len(sb)
        nr = nb // 2
        A = np.stack([b.ravel() for b in sb], axis=1)
        ata = np.zeros((nb, nb))
        atb_t = np.zeros(nb)
        ata_r = np.zeros((nr, nr))
        atb_r = np.zeros(nr)
        for f in rows:
            wgt = (f["ws"] * (r >= 0.45)).ravel()
            Aw = A * wgt[:, None]
            ata += A.T @ Aw
            atb_t += Aw.T @ vt_of(f).ravel()
            wr = (f["ws"] * (r >= 0.45) * (r <= 0.9)).ravel()
            Ar = A[:, :nr]
            Arw = Ar * wr[:, None]
            ata_r += Ar.T @ Arw
            atb_r += Arw.T @ vr_of(f).ravel()
        ridge = 1e-3 * np.trace(ata) / nb * np.eye(nb)
        ridge_r = 1e-3 * np.trace(ata_r) / nr * np.eye(nr)
        # smoothness along the limb: periodic second differences of the node values (slopes at 0.1 weight)
        d2 = np.zeros((nr, nr))
        for i in range(nr):
            d2[i, (i - 1) % nr], d2[i, i], d2[i, (i + 1) % nr] = 1.0, -2.0, 1.0
        pen = np.zeros((nb, nb))
        pen[:nr, :nr] = d2.T @ d2
        pen[nr:, nr:] = 0.1 * d2.T @ d2
        pen *= smoothing * np.trace(ata) / nb
        vr = np.concatenate([np.linalg.solve(ata_r + ridge_r + pen[:nr, :nr], atb_r), np.zeros(nr)])
        return {"vt": np.linalg.solve(ata + ridge + pen, atb_t).tolist(), "vr": vr.tolist()}

    def fit_inner(rows: list[dict]) -> dict:
        # unknowns: u0, v0, w0, w1, k ; equations for u and v
        ata = np.zeros((5, 5))
        atb = np.zeros(5)
        for f in rows:
            wgt = f["wi"].ravel()
            X, Y, RR = dx.ravel(), dy.ravel(), r.ravel()
            one, zero = np.ones_like(X), np.zeros_like(X)
            Au = np.stack([one, zero, -Y, -Y * RR, X], axis=1)
            Av = np.stack([zero, one, X, X * RR, Y], axis=1)
            for A, bvec in ((Au, f["u"].ravel()), (Av, f["v"].ravel())):
                Aw = A * wgt[:, None]
                ata += A.T @ Aw
                atb += Aw.T @ bvec
        sol = np.linalg.solve(ata + 1e-6 * np.trace(ata) * np.eye(5), atb)
        return dict(zip(("u0", "v0", "w0", "w1", "k"), (float(x) for x in sol)))

    def quadrants(u: np.ndarray, v: np.ndarray, m: np.ndarray) -> list[float]:
        vt = (-dy * u + dx * v) / r
        out = []
        for lo, hi in QUADRANTS:
            sel = ((ang >= 360 + lo) | (ang < hi)) if lo < 0 else ((ang >= lo) & (ang < hi))
            s = m & sel & (r > 0.8) & (r < 1.2)
            out.append(round(float(vt[s].mean()) * R, 2))
        return out

    result: dict = {"reference": {"centre_px": REF[:2], "r95_px": REF[2], "fps": FPS}, "smoothing": smoothing, "fits": {}}
    for name, (a, b) in PHASES.items():
        rows = [f for f in per_frame if a <= f["frame"] <= b]
        sh, inn = fit_shell(rows), fit_inner(rows)
        us, vs = shell_velocity(sh, dx, dy)
        ui, vi = inner_velocity(inn, dx, dy)
        pred, meas = [], []
        for f in rows:
            # predicted flow: the groups' own fields blended by the group weights of this frame
            tot = f["ws"] + f["wi"] + 1e-9
            pu = (f["ws"] * us + f["wi"] * ui) / tot
            pv = (f["ws"] * vs + f["wi"] * vi) / tot
            pred.append(quadrants(pu, pv, f["m"]))
            meas.append(quadrants(f["u"], f["v"], f["m"]))
        result["fits"][name] = {
            "shell": sh,
            "inner": inn,
            "quadrants_E_S_W_N_px_s": {"predicted_median": np.median(pred, axis=0).round(2).tolist(), "measured_median": np.median(meas, axis=0).round(2).tolist()},
        }
    # each frame's speed against the A-C pattern
    sh = result["fits"]["AC"]["shell"]
    inn = result["fits"]["AC"]["inner"]
    us, vs = shell_velocity(sh, dx, dy)
    ui, vi = inner_velocity(inn, dx, dy)
    profile = []
    for f in per_frame:
        ws = f["ws"]
        num = float((ws * (f["u"] * us + f["v"] * vs)).sum())
        den = float((ws * (us * us + vs * vs)).sum()) + 1e-12
        wi = f["wi"]
        num_i = float((wi * (f["u"] * ui + f["v"] * vi)).sum())
        den_i = float((wi * (ui * ui + vi * vi)).sum()) + 1e-12
        profile.append({"frame": f["frame"], "shell_scale": round(num / den, 3), "inner_scale": round(num_i / den_i, 3)})
    result["speed_profile_vs_AC"] = profile
    meas = json.loads((Path(__file__).resolve().parents[3] / "docs/design/reference/official/orb-motion-measurements.json").read_text())
    result["r95_timeline"] = [{"frame": f["frame"], "r95": f["r95"]} for f in meas["motion_frames"]]
    Path(out_path).write_text(json.dumps(result, indent=1))
    for name, fit in result["fits"].items():
        print(name, "inner", {k: round(v, 4) for k, v in fit["inner"].items()}, "quadrants", fit["quadrants_E_S_W_N_px_s"])
    print("speed profile", [(p["frame"], p["shell_scale"], p["inner_scale"]) for p in profile])
    return 0


if __name__ == "__main__":
    sys.exit(main())
