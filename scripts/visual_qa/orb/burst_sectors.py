"""Turn of the Orb's outer rib layer per 30-degree sector, frame to frame (analysis tool, not product code).

    python -I burst_sectors.py <frames dir> <first> <last> <out.json> [<frames.json> <capture index of frame 1>]

Frames are 416x368 `f*.png` in the reference clip's geometry: the clip itself, or a renderer capture rescaled
with rescale.py. For each pair of consecutive frames and each sector centre (0, 30, ..., 330 degrees, screen
angles with y down), the arcs of the rings at 0.95, 1.00, 1.05 and 1.10 R over the sector's +-20 degrees are
correlated with the previous frame's arcs over shifts of up to +-15 degrees (0.1-degree steps, parabolic peak).
The best shift is the sector's turn in that step (negative = counter-clockwise on screen) and its correlation
says how well the step was followed. The steps are summed from <first> to <last>.

A step whose best shift lies on the search limit was not followed: it is reported as lost and left out of the
total (the clip's last step, frame 38 to 39, is lost in the sectors 120-180, where the smear is longest).

A uniform growth carries structure radially through fixed rings, which the arcs read as a change of texture:
for a renderer capture give its frames.json and the capture index of rescaled frame 1, and each frame's arcs are
read at r (1 + growth), the growth that frame was drawn with. The clip's own outline grows by changing its
shape, not by scaling (its quadrants' radial profiles stretch by 1 % at most), so it is read without.
"""

from __future__ import annotations

import json
import sys

import numpy as np
from PIL import Image
from scipy import ndimage

CX, CY, R = 208.04, 180.31, 123.22  # the clip's frame-1 centroid and r95 (orb-motion-measurements.json)
RINGS = (0.95, 1.0, 1.05, 1.10)
HALF, STEP, LIMIT = 20.0, 0.1, 15.0
CENTRES = tuple(range(0, 360, 30))


def luminance(path: str) -> np.ndarray:
    rgb = np.asarray(Image.open(path).convert("RGB")).astype(np.float64)
    return rgb @ np.array([0.299, 0.587, 0.114])


def arc(img: np.ndarray, radius: float, deg: np.ndarray) -> np.ndarray:
    t = np.radians(deg)
    rows = CY - 0.5 + radius * np.sin(t)
    cols = CX - 0.5 + radius * np.cos(t)
    return ndimage.map_coordinates(img, [rows, cols], order=1)


def turn(cur: np.ndarray, prev: np.ndarray, centre: float, g_cur: float, g_prev: float) -> tuple[float, float, bool]:
    """(turn in degrees, peak correlation, lost) of one sector between two frames."""
    th = np.arange(centre - HALF, centre + HALF, STEP)
    k = round(LIMIT / STEP)
    wide = centre - HALF + (np.arange(len(th) + 2 * k) - k) * STEP
    score = np.zeros(2 * k + 1)
    for ring in RINGS:
        f = arc(cur, ring * R * (1 + g_cur), th)
        f = (f - f.mean()) / (f.std() + 1e-9)
        e = arc(prev, ring * R * (1 + g_prev), wide)
        win = np.lib.stride_tricks.sliding_window_view(e, len(th))
        win = (win - win.mean(1, keepdims=True)) / (win.std(1, keepdims=True) + 1e-9)
        score += win @ f / len(th)
    j = int(np.argmax(score))
    off = 0.0
    if 0 < j < len(score) - 1:
        y0, y1, y2 = score[j - 1 : j + 2]
        den = y0 - 2 * y1 + y2
        off = 0.5 * (y0 - y2) / den if den < 0 else 0.0
    # the content now at theta was at theta + shift in the previous frame: it moved by -shift
    return -(j - k + off) * STEP, float(score[j] / len(RINGS)), j in (0, len(score) - 1)


def main() -> int:
    frames, first, last, out = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
    growth = dict.fromkeys(range(first, last + 1), 0.0)
    if len(sys.argv) > 6:
        with open(sys.argv[5]) as fh:
            captured = json.load(fh)["frames"]
        index = int(sys.argv[6])
        growth = {n: float(captured[index + n - 1]["orb"]["uniforms"]["growth"]) for n in growth}
    total = dict.fromkeys(CENTRES, 0.0)
    worst = dict.fromkeys(CENTRES, 1.0)
    lost: dict[int, list[int]] = {c: [] for c in CENTRES}
    steps: dict[int, list[float | None]] = {c: [] for c in CENTRES}
    prev = luminance(f"{frames}/f{first:03d}.png")
    for n in range(first + 1, last + 1):
        cur = luminance(f"{frames}/f{n:03d}.png")
        for c in CENTRES:
            t, corr, gone = turn(cur, prev, c, growth[n], growth[n - 1])
            if gone:
                lost[c].append(n)
                steps[c].append(None)
                continue
            total[c] += t
            worst[c] = min(worst[c], corr)
            steps[c].append(round(t, 2))
        prev = cur
    doc = {
        "frames": [first, last],
        "rings_R": list(RINGS),
        "growth_undone": len(sys.argv) > 6,
        "total_deg": {c: round(total[c], 2) for c in CENTRES},
        "min_corr": {c: round(worst[c], 2) for c in CENTRES},
        "lost_steps": lost,
        "per_step_deg": steps,
    }
    with open(out, "w") as fh:
        json.dump(doc, fh, indent=1)
    print(f"outer ribs, frames {first} -> {last}: turn per sector (deg, negative = counter-clockwise), min corr")
    for c in CENTRES:
        note = f"  lost steps {lost[c]}" if lost[c] else ""
        print(f"  {c:3d}: {total[c]:+7.1f}  ({worst[c]:.2f}){note}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
