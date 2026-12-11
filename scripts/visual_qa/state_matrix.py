"""Gate V-4 over the captures of state_matrix.sh (analysis tool, not product code).

    python -I state_matrix.py <out-dir> <state>...

For the home screen and the dashboard: every capture's V-2 and V-3 verdicts (from compare_home.py's
reports), the largest pixel difference inside the Orb's box between every pair of states, and the mean
CIEDE2000 colour difference of each state's Orb box against idle (V-4: at most 1). It also counts the pixels
outside the Orb's box that change against idle, to show that a state reached the page where something
displays it (the dashboard's Intelligence panel; the home screen shows no state). Writes
<out-dir>/state-matrix.json; exit status 1 if a check fails.
"""

from __future__ import annotations

import json
import sys
from itertools import combinations
from pathlib import Path

import numpy as np
from PIL import Image
from skimage.color import deltaE_ciede2000, rgb2lab

ART_W, ART_H = 1330, 1183


def orb_box(meta: dict) -> tuple[int, int, int, int]:
    """The art's rectangle in capture pixels, from the declared frame (origin x, origin y, scale x, scale y)."""
    ox, oy, sx, sy = meta["orb"]["frame"]
    dpr = meta.get("dpr", 1)
    return (int(np.floor(ox * dpr)), int(np.floor(oy * dpr)), int(np.ceil((ox + ART_W * sx) * dpr)), int(np.ceil((oy + ART_H * sy) * dpr)))


def main() -> int:
    out = Path(sys.argv[1])
    states = sys.argv[2:]
    result: dict[str, dict] = {}
    ok = True
    for view in ("home", "dash"):
        imgs, boxes, verdicts = {}, {}, {}
        for s in states:
            meta = json.loads((out / f"{view}-{s}.json").read_text())
            imgs[s] = np.asarray(Image.open(out / f"{view}-{s}.png").convert("RGB"), np.int16)
            boxes[s] = orb_box(meta)
            rep = json.loads((out / f"{view}-{s}-report.json").read_text())
            verdicts[s] = {k: rep[k]["pass"] for k in ("V-2", "V-3") if isinstance(rep.get(k), dict) and "pass" in rep[k]}
        box = boxes["idle"]
        same_box = all(b == box for b in boxes.values())
        x0, y0, x1, y1 = box
        crop = {s: imgs[s][y0:y1, x0:x1] for s in states}
        pair_max = max(int(np.abs(crop[a] - crop[b]).max()) for a, b in combinations(states, 2))
        lab_idle = rgb2lab(crop["idle"].astype(np.uint8))
        de = {s: round(float(deltaE_ciede2000(lab_idle, rgb2lab(crop[s].astype(np.uint8))).mean()), 4) for s in states}
        outside = {}
        for s in states:
            d = np.abs(imgs[s] - imgs["idle"]).max(axis=2)
            d[y0:y1, x0:x1] = 0
            outside[s] = int((d > 24).sum())
        passed = same_box and pair_max == 0 and max(de.values()) <= 1 and all(all(v.values()) and v for v in verdicts.values())
        ok &= passed
        result[view] = {"orb_box": box, "same_box_in_every_state": same_box, "pair_max_diff_in_orb_box": pair_max,
                        "mean_de2000_vs_idle": de, "pixels_changed_outside_orb_vs_idle": outside, "verdicts": verdicts, "pass": passed}
        print(f"{view:<5} box {box} same {same_box}  pairwise max diff {pair_max}  max mean dE {max(de.values())}  "
              f"V-2/V-3 all pass {all(all(v.values()) and v for v in verdicts.values())}  outside-orb changes {min(outside.values())}-{max(outside.values())}  {'PASS' if passed else 'FAIL'}")
    (out / "state-matrix.json").write_text(json.dumps(result, indent=1))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
