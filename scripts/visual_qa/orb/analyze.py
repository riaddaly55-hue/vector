"""Frame-by-frame motion analysis of the Orb reference video (analysis tool, not product code).

Outputs motion.json with per-frame measurements and a summary:
- orb segmentation (orange hue mask), centroid, robust radius, area
- luminance: total orb energy, core brightness, outer-shell brightness
- background (camera) motion from optical flow outside the orb
- per-band angular velocity (core / middle / outer shell) from dense optical flow in polar
  coordinates around the orb centre, and radial (breathing) velocity
- cumulative in-plane rotation of each band against frame 1 from log-polar phase correlation
"""

from __future__ import annotations

import glob
import json
import math
import sys

import cv2
import numpy as np

FPS = 50 / 3
frames = [cv2.imread(p) for p in sorted(glob.glob(sys.argv[1] + "/f*.png"))]
H, W = frames[0].shape[:2]
yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)


def orb_mask(bgr: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    m = ((h >= 5) & (h <= 32) & (s >= 70) & (v >= 80)).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    return m, v.astype(np.float32) / 255.0


def robust_radius(m: np.ndarray, cx: float, cy: float, q: float = 0.95) -> float:
    r = np.hypot(xx - cx, yy - cy)[m > 0]
    return float(np.quantile(r, q)) if r.size else 0.0


per = []
masks = []
for i, f in enumerate(frames):
    m, v = orb_mask(f)
    w = v * m
    tot = float(w.sum())
    cx = float((w * xx).sum() / tot)
    cy = float((w * yy).sum() / tot)
    r95 = robust_radius(m, cx, cy, 0.95)
    r80 = robust_radius(m, cx, cy, 0.80)
    rr = np.hypot(xx - cx, yy - cy)
    core = m.astype(bool) & (rr < 0.18 * r95)
    shell = m.astype(bool) & (rr > 0.75 * r95)
    lab = cv2.cvtColor(f, cv2.COLOR_BGR2LAB)
    ys, xs = np.nonzero(m)
    per.append(
        {
            "frame": i + 1,
            "t": round(i / FPS, 4),
            "cx": round(cx, 2),
            "cy": round(cy, 2),
            "r95": round(r95, 2),
            "r80": round(r80, 2),
            "bbox": [int(np.quantile(xs, 0.005)), int(np.quantile(ys, 0.005)),
                     int(np.quantile(xs, 0.995)), int(np.quantile(ys, 0.995))],
            "area_px": int(m.sum()),
            "energy": round(tot, 1),
            "core_v": round(float(v[core].mean()) if core.any() else 0.0, 4),
            "shell_v": round(float(v[shell].mean()) if shell.any() else 0.0, 4),
            "mean_bgr_orb": [round(float(c), 1) for c in f[m > 0].mean(axis=0)],
            "mean_lab_orb": [round(float(c), 1) for c in lab[m > 0].mean(axis=0)],
        }
    )
    masks.append(m)

# dense optical flow between consecutive frames
dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
grays = [cv2.cvtColor(f, cv2.COLOR_BGR2GRAY) for f in frames]
bands = {"core": (0.0, 0.25), "middle": (0.25, 0.70), "outer": (0.70, 1.10)}
for i in range(1, len(frames)):
    flow = dis.calc(grays[i - 1], grays[i], None)
    u, v = flow[..., 0], flow[..., 1]
    p = per[i - 1]
    cx, cy, R = p["cx"], p["cy"], p["r95"]
    dx, dy = xx - cx, yy - cy
    r = np.hypot(dx, dy) + 1e-6
    vt = (-dy * u + dx * v) / r  # tangential (positive = clockwise on screen, y down)
    vr = (dx * u + dy * v) / r
    m = masks[i - 1].astype(bool)
    bg = (~cv2.dilate(masks[i - 1], np.ones((25, 25), np.uint8)).astype(bool)) & (yy < H - 10)
    mag = np.hypot(u, v)
    rec = per[i]
    rec["bg_flow_px"] = [round(float(np.median(u[bg])), 3), round(float(np.median(v[bg])), 3)]
    rec["orb_flow_mean_px"] = [round(float(u[m].mean()), 3), round(float(v[m].mean()), 3)]
    for name, (a, b) in bands.items():
        sel = m & (r >= a * R) & (r < b * R)
        if sel.sum() < 30:
            continue
        omega = float(np.median(vt[sel] / r[sel]))  # rad / frame, + = clockwise on screen
        rec[f"{name}_omega_deg_s"] = round(math.degrees(omega) * FPS, 2)
        rec[f"{name}_vr_px_s"] = round(float(np.median(vr[sel])) * FPS, 2)
        rec[f"{name}_speed_px_s"] = round(float(np.median(mag[sel])) * FPS, 2)
        rec[f"{name}_speed_p90_px_s"] = round(float(np.quantile(mag[sel], 0.9)) * FPS, 2)


# cumulative in-plane rotation per band against frame 1 via log-polar phase correlation
def logpolar(img: np.ndarray, cx: float, cy: float, R: float, a: float, b: float) -> np.ndarray:
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32)
    lp = cv2.warpPolar(g, (256, 720), (cx, cy), R * 1.15, cv2.WARP_POLAR_LINEAR)
    lo, hi = int(a / 1.15 * 256), int(min(b / 1.15, 1.0) * 256)
    out = np.zeros_like(lp)
    out[:, lo:hi] = lp[:, lo:hi]
    return out


p0 = per[0]
for name, (a, b) in bands.items():
    ref = logpolar(frames[0], p0["cx"], p0["cy"], p0["r95"], a, b)
    win = cv2.createHanningWindow((ref.shape[1], ref.shape[0]), cv2.CV_32F)
    for i in range(1, len(frames)):
        # same centre and radius for both so only rotation shows as a row shift
        cur = logpolar(frames[i], p0["cx"], p0["cy"], p0["r95"], a, b)
        (sx, sy), resp = cv2.phaseCorrelate(ref * win, cur * win)
        per[i][f"{name}_rot_deg"] = round(sy * 360.0 / 720.0, 2)  # + = clockwise on screen
        per[i][f"{name}_rot_resp"] = round(float(resp), 3)


def series(k: str) -> np.ndarray:
    return np.array([p.get(k, np.nan) for p in per], dtype=float)


summary = {
    "frames": len(frames),
    "fps": FPS,
    "duration_s": len(frames) / FPS,
    "size": [W, H],
}
for k in ["cx", "cy", "r95", "r80", "energy", "core_v", "shell_v", "area_px"]:
    s = series(k)
    summary[k] = {
        "first": float(s[0]), "last": float(s[-1]), "min": float(np.nanmin(s)),
        "max": float(np.nanmax(s)), "mean": float(np.nanmean(s)), "std": float(np.nanstd(s)),
    }
for name in bands:
    s = series(f"{name}_omega_deg_s")[1:]
    summary[f"{name}_omega_deg_s"] = {
        "mean_first_half": float(np.nanmean(s[: len(s) // 2])),
        "mean_second_half": float(np.nanmean(s[len(s) // 2:])),
        "mean_last_8": float(np.nanmean(s[-8:])),
        "min": float(np.nanmin(s)), "max": float(np.nanmax(s)),
    }
    s2 = series(f"{name}_speed_px_s")[1:]
    summary[f"{name}_speed_px_s"] = {
        "mean_first_half": float(np.nanmean(s2[: len(s2) // 2])),
        "mean_last_8": float(np.nanmean(s2[-8:])),
    }
bgf = np.array([p.get("bg_flow_px", [np.nan, np.nan]) for p in per[1:]], dtype=float)
summary["background_flow_px_per_frame"] = {
    "median_abs_u": float(np.nanmedian(np.abs(bgf[:, 0]))),
    "median_abs_v": float(np.nanmedian(np.abs(bgf[:, 1]))),
    "max_abs": float(np.nanmax(np.abs(bgf))),
}
json.dump({"summary": summary, "frames": per}, open(sys.argv[2], "w"), indent=1)
print(json.dumps(summary, indent=1))
cols = ["frame", "cx", "cy", "r95", "energy", "core_v", "shell_v", "bg_flow_px",
        "core_omega_deg_s", "middle_omega_deg_s", "outer_omega_deg_s", "outer_speed_px_s",
        "core_rot_deg", "middle_rot_deg", "outer_rot_deg", "outer_rot_resp"]
for p in per:
    print(" ".join(f"{c}={p.get(c)}" for c in cols))
