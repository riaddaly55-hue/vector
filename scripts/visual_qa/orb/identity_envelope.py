"""How far the Orb departs from its own first frame: the reference clip and a renderer capture side by side.

    python -I identity_envelope.py <clip frames dir> <rescaled render frames dir> <out.json>

Both directories hold f001.png... at the clip's geometry (the clip's own frames, extracted as in README.md, and
a capture brought to the clip's scale by rescale.py, from a frame drawn at rest). Each frame is compared with
frame 1 of its own sequence:

- silhouette IoU (the orange mask of analyze.py, closed, holes filled, largest piece);
- NCC of luminance over the union of the two silhouettes, within 1.25 R;
- the bottom of the silhouette below frame 1's (central columns, in R);
- the left limb's turn (motion_report.limb_turn) from frame to frame, summed: degrees, negative is
  counter-clockwise on screen. The clip's texture changes too much for one comparison with frame 1.

motion_report.py takes its in-motion identity limits (CLIP_IOU_MIN, CLIP_NCC_MEAN) and the clip's limb turn
(CLIP_LIMB_TURN_DEG) from this tool's numbers for clip frames 1-29, the idle stroke (measured 2026-12-11).
"""

from __future__ import annotations

import glob
import json
import os
import sys

import cv2
import numpy as np
from scipy import ndimage

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from motion_report import limb_turn

# clip frame 1's centroid and r95 (orb-motion-measurements.json, motion_summary cx/cy/r95 "first")
CX, CY, R95 = 208.04, 180.31, 123.22
STROKE = 29  # clip frames 1-29: the idle stroke (phase D, the burst, follows)


def orange(bgr):
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    m = (h >= 5) & (h <= 32) & (s >= 70) & (v >= 80)
    return ndimage.binary_opening(m, np.ones((2, 2), bool))


def silhouette(m):
    m = ndimage.binary_fill_holes(ndimage.binary_closing(m, np.ones((7, 7), bool)))
    lab, n = ndimage.label(m)
    if n > 1:
        sizes = ndimage.sum(m, lab, range(1, n + 1))
        m = lab == (1 + int(np.argmax(sizes)))
    return m


def lum(bgr):
    return bgr.astype(float) @ np.array([0.114, 0.587, 0.299])


def ncc(a, b):
    a = a - a.mean()
    b = b - b.mean()
    return float((a * b).sum() / np.sqrt((a * a).sum() * (b * b).sum() + 1e-12))


def envelope(frames_dir):
    files = sorted(glob.glob(os.path.join(frames_dir, "f*.png")))
    b0 = cv2.imread(files[0])
    s0, l0 = silhouette(orange(b0)), lum(b0)
    h, w = s0.shape
    yy, xx = np.mgrid[0:h, 0:w]
    disk = np.hypot(xx - CX, yy - CY) < 1.25 * R95
    cols = np.abs(xx[0] - CX) < 0.5 * R95
    bottom0 = np.nonzero(s0[:, cols].any(axis=1))[0].max()
    rows, turn, prev = [], 0.0, l0
    for i, p in enumerate(files):
        b = cv2.imread(p)
        s, li = silhouette(orange(b)), lum(b)
        if i:
            turn += limb_turn(li, prev, CX, CY, R95)[0]
        prev = li
        union = (s | s0) & disk
        rows.append(
            {
                "frame": i + 1,
                "iou": round(float((s & s0).sum() / max(1, (s | s0).sum())), 4),
                "ncc": round(ncc(li[union], l0[union]), 4),
                "below_R": round(
                    float(np.nonzero(s[:, cols].any(axis=1))[0].max() - bottom0) / R95,
                    4,
                ),
                "limb_turn_deg": round(turn, 3),
            }
        )
    stroke = rows[:STROKE]
    summary = {
        "iou_min": min(r["iou"] for r in stroke),
        "ncc_min": min(r["ncc"] for r in stroke),
        "ncc_mean": round(float(np.mean([r["ncc"] for r in stroke])), 4),
        "below_max_R": max(r["below_R"] for r in stroke),
        "limb_turn_deg": stroke[-1]["limb_turn_deg"],
        "limb_turn_min_deg": min(r["limb_turn_deg"] for r in stroke),
    }
    return {"stroke_frames": STROKE, "summary": summary, "frames": rows}


def main():
    if len(sys.argv) != 4:
        print(__doc__)
        sys.exit(2)
    out = {"clip": envelope(sys.argv[1]), "render": envelope(sys.argv[2])}
    with open(sys.argv[3], "w") as fh:
        json.dump(out, fh, indent=1)
    print(
        json.dumps({k: v["summary"] for k, v in out.items()}, indent=1),
    )


if __name__ == "__main__":
    main()
