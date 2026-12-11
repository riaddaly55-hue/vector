"""Per-layer motion of the Orb in a frame sequence (analysis tool, not product code).

    python -I measure_layers.py <frames dir> <layers.npz> <out.json> (clip | render) [first] [last]

Frames are 416x368 `f*.png` at 50/3 fps in the reference clip's geometry: the clip itself (`clip`), or a
renderer capture rescaled with rescale.py (`render`). The six layer weights of layers.py are mapped from the
art into frame 1 (`clip`: registered to the clip's first frame by a similarity transform, scale from r95 and
rotation and translation by ECC; `render`: the renderer's exact placement, anchor on the clip's centroid and
417.5 art px = the clip's r95) and then carried along the measured flow, so each layer is followed as it
moves. Optical flow is DIS (medium), as in analyze.py and analyze2.py.

Per frame and layer (weights = layer weight x the frame's orange Orb mask x its value): mean velocity (u, v)
in R/s, mean tangential and radial velocity in R/s (tangential positive = clockwise on screen), and the mean
angular velocity in deg/s for layers away from the centre. For the ribs, also the mean tangential velocity
per quadrant E, S, W, N, as analyze2.py measures the shell (px/s). Velocities are in units of the clip's r95
(123.22 px), so clip and renderer compare directly.
"""

from __future__ import annotations

import glob
import json
import math
import sys
from pathlib import Path

import cv2
import numpy as np

ART = Path(__file__).resolve().parents[3] / "docs/design/reference/official/orb-identity-1330x1183.webp"
FPS = 50 / 3
REF = (208.04, 180.31, 123.22)  # the clip's frame-1 centroid and r95 (orb-motion-measurements.json)
ANCHOR = (645.5, 564.24)
RADIUS = 417.5
LAYERS = ("core", "filaments", "circles", "rings", "ribs", "particles")
QUADRANTS = ((-45, 45), (45, 135), (135, 225), (225, 315))


def orange(bgr: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    m = (hsv[..., 0] >= 5) & (hsv[..., 0] <= 32) & (hsv[..., 1] >= 70) & (hsv[..., 2] >= 80)
    return m, hsv[..., 2].astype(np.float32) / 255.0


def art_to_frame(art_lum: np.ndarray, frame: np.ndarray, mode: str) -> np.ndarray:
    """2x3 affine from art pixel coordinates (pixel centres) to frame pixel coordinates."""
    s = REF[2] / RADIUS
    ax, ay = ANCHOR[0] - 0.5, ANCHOR[1] - 0.5
    base = np.float32([[s, 0, REF[0] - s * ax], [0, s, REF[1] - s * ay]])
    if mode == "render":
        return base
    # registration to the clip's first frame: rotation and translation by ECC on blurred luminance
    h, w = frame.shape[:2]
    art_small = cv2.warpAffine(art_lum, base, (w, h), flags=cv2.INTER_AREA)
    tgt = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY).astype(np.float32) / 255.0
    a = cv2.GaussianBlur(art_small, (0, 0), 1.2)
    b = cv2.GaussianBlur(tgt, (0, 0), 1.2)
    warp = np.eye(2, 3, dtype=np.float32)
    mask = (cv2.GaussianBlur(art_small, (0, 0), 6) > 0.02).astype(np.uint8)
    _, warp = cv2.findTransformECC(b, a, warp, cv2.MOTION_EUCLIDEAN, (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 200, 1e-6), mask, 5)
    # warp maps frame -> art_small coordinates; invert and compose with base
    full = np.vstack([warp, [0, 0, 1]])
    inv = np.linalg.inv(full)[:2]
    return (np.vstack([inv, [0, 0, 1]]) @ np.vstack([base, [0, 0, 1]]))[:2].astype(np.float32)


def main() -> int:
    src, npz, out_path, mode = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
    files = sorted(glob.glob(src + "/f*.png"))
    first = int(sys.argv[5]) if len(sys.argv) > 5 else 1
    last = int(sys.argv[6]) if len(sys.argv) > 6 else len(files)
    frames = [cv2.imread(f) for f in files]
    grays = [cv2.cvtColor(f, cv2.COLOR_BGR2GRAY) for f in frames]
    h, w = grays[0].shape
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    lay = np.load(npz)
    art = cv2.imread(str(ART))
    lum = art.max(axis=2).astype(np.float32) / 255.0
    T = art_to_frame(lum, frames[first - 1], mode)
    sx = math.hypot(T[0, 0], T[1, 0])
    rot = math.degrees(math.atan2(T[1, 0], T[0, 0]))
    # layer weights in frame `first`: area-averaged into the frame (INTER_AREA via a supersampled warp)
    weights = {k: cv2.warpAffine(lay[k], T, (w, h), flags=cv2.INTER_AREA) for k in LAYERS}
    dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    cx, cy, R = REF
    dx, dy = xx - cx, yy - cy
    r = np.hypot(dx, dy) + 1e-6
    ang = (np.degrees(np.arctan2(dy, dx)) + 360) % 360
    rows = []
    for k in range(first, last):
        flow = dis.calc(grays[k - 1], grays[k], None)
        u, v = flow[..., 0], flow[..., 1]
        m, val = orange(frames[k - 1])
        vt = (-dy * u + dx * v) / r
        vr = (dx * u + dy * v) / r
        row = {"frame": k + 1}
        for name in LAYERS:
            wgt = weights[name] * m * val
            tot = float(wgt.sum())
            if tot < 5:
                continue
            def mean(a: np.ndarray, w: np.ndarray = wgt, t: float = tot) -> float:
                return float((w * a).sum() / t)

            rec = {
                "u_R_s": round(mean(u) * FPS / R, 4),
                "v_R_s": round(mean(v) * FPS / R, 4),
                "vt_R_s": round(mean(vt) * FPS / R, 4),
                "vr_R_s": round(mean(vr) * FPS / R, 4),
                "weight": round(tot, 1),
            }
            if name != "core":
                rec["omega_deg_s"] = round(math.degrees(mean(vt / r)) * FPS, 2)
            else:
                rec["omega_deg_s"] = round(math.degrees(float(np.median((vt / r)[wgt > 0.05 * wgt.max()]))) * FPS, 2)
            if name == "ribs":
                q = []
                for lo, hi in QUADRANTS:
                    sel = ((ang >= 360 + lo) | (ang < hi)) if lo < 0 else ((ang >= lo) & (ang < hi))
                    ws = wgt * sel
                    q.append(round(float((ws * vt).sum() / max(ws.sum(), 1e-6)) * FPS, 2))
                rec["vt_quadrants_E_S_W_N_px_s"] = q
            row[name] = rec
        rows.append(row)
        # carry the layers along the flow: content at x in frame k-1 is at x + flow(x) in frame k
        mapx, mapy = xx - u, yy - v
        weights = {n: cv2.remap(weights[n], mapx, mapy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT) for n in LAYERS}
    out = {"source": src, "mode": mode, "art_to_frame": T.tolist(), "scale": round(sx, 5), "rotation_deg": round(rot, 3), "frames": rows}
    with open(out_path, "w") as fh:
        json.dump(out, fh, indent=1)
    print(json.dumps({"scale": out["scale"], "rotation_deg": out["rotation_deg"], "frames": len(rows)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
