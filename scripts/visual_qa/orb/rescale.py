"""Rescale frames of a renderer capture to the reference clip's geometry (analysis tool, not product code).

    python -I rescale.py <capture dir> <out dir> <orb-motion-measurements.json> [first] [count] [cx,cy,r95]

Takes `count` frames (default 39, the clip's length) of `<capture dir>/f*.png` from index `first` (default 40),
scales them so that the Orb's r95 equals the clip's frame 1 and moves its centroid onto the clip's, and writes
416x368 frames `f001.png`... that `analyze.py` and `analyze2.py` read like the clip's own frames.

One transform is used for every frame (the page's camera is static), so light changing inside the Orb never
moves the frame. It comes from the first used frame, or from `cx,cy,r95` in capture pixels when given; give it
for a burst, whose first frames are brighter than the Orb at rest. The Orb mask is the one `analyze.py` uses.
"""

from __future__ import annotations

import glob
import json
import os
import sys

import cv2
import numpy as np


def geometry(bgr: np.ndarray) -> tuple[float, float, float]:
    """Centroid (value-weighted) and r95 of the orange Orb mask, as in analyze.py."""
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    m = ((h >= 5) & (h <= 32) & (s >= 70) & (v >= 80)).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    w = (v.astype(np.float32) / 255) * m
    rows, cols = m.shape
    yy, xx = np.mgrid[0:rows, 0:cols].astype(np.float32)
    total = w.sum()
    cx = float((w * xx).sum() / total)
    cy = float((w * yy).sum() / total)
    r = np.hypot(xx - cx, yy - cy)[m > 0]
    return cx, cy, float(np.quantile(r, 0.95))


def main() -> None:
    src, out, meas = sys.argv[1], sys.argv[2], sys.argv[3]
    first = int(sys.argv[4]) if len(sys.argv) > 4 else 40
    count = int(sys.argv[5]) if len(sys.argv) > 5 else 39
    os.makedirs(out, exist_ok=True)
    with open(meas) as fh:
        ref = json.load(fh)["motion_frames"][0]
    ref_cx, ref_cy, ref_r = ref["cx"], ref["cy"], ref["r95"]
    files = sorted(glob.glob(os.path.join(src, "f*.png")))[first : first + count]
    if len(sys.argv) > 6:
        cx, cy, r95 = (float(v) for v in sys.argv[6].split(","))
    else:
        cx, cy, r95 = geometry(cv2.imread(files[0]))
    s = ref_r / r95
    print("capture geometry", round(cx, 2), round(cy, 2), round(r95, 2), "scale", round(s, 5), "reference", ref_cx, ref_cy, ref_r)
    # pixel-centre convention: x' = (x + 0.5) * s - 0.5
    sx, sy = (cx + 0.5) * s - 0.5, (cy + 0.5) * s - 0.5
    shift = np.float32([[1, 0, ref_cx - sx], [0, 1, ref_cy - sy]])
    for i, path in enumerate(files):
        small = cv2.resize(cv2.imread(path), None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
        frame = cv2.warpAffine(small, shift, (416, 368), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
        cv2.imwrite(os.path.join(out, f"f{i + 1:03d}.png"), frame)
    print("rescaled frame 1 geometry", [round(x, 2) for x in geometry(cv2.imread(os.path.join(out, "f001.png")))])


if __name__ == "__main__":
    main()
