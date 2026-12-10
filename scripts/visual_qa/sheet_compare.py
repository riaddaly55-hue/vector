"""Compare the design-sheet harness capture with the reference sheet, tile by tile.

  python3 scripts/visual_qa/sheet_compare.py <reference.jpg> <live.png> <outdir> [regions/sheet.json]

For every tile of regions/sheet.json the reference and live crops are compared with compare.py
(MAE, SSIM, edge F1, structure; same metrics as the dashboard) over the whole tile and its regions.
Writes <outdir>/<tile>-{ref,live,side,overlay,diff,edges,ssim,report}.png/json, a full-sheet
side-by-side / overlay / heat map, and summary.json. No metric here is a "percentage pixel-perfect".
"""
import json
import os
import sys

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import compare  # noqa: E402


def main(ref_p, live_p, out, spec_p):
    spec = json.load(open(spec_p))
    os.makedirs(out, exist_ok=True)
    ref = Image.open(ref_p).convert("RGB")
    live = Image.open(live_p).convert("RGB").resize(ref.size)
    summary = {}
    for tid, t in spec["tiles"].items():
        box = tuple(t["box"])
        rp, lp = os.path.join(out, f"{tid}-ref.png"), os.path.join(out, f"{tid}-live.png")
        ref.crop(box).save(rp)
        live.crop(box).save(lp)
        sp = os.path.join(out, f"{tid}-spec.json")
        json.dump({"regions": t["regions"], **({"retired": t["retired"]} if "retired" in t else {})}, open(sp, "w"))
        print(f"== {tid}")
        compare.main(rp, lp, os.path.join(out, tid), sp)
        rep = json.load(open(os.path.join(out, f"{tid}-report.json")))
        summary[tid] = {"overall": rep["overall"], "regions": rep["regions"], **({"retired": rep["retired"]} if "retired" in rep else {})}
    a, b = np.asarray(ref, float), np.asarray(live, float)
    Image.fromarray(np.concatenate([a, b], 1).astype(np.uint8)).save(os.path.join(out, "sheet-side.png"))
    Image.fromarray(((a + b) / 2).astype(np.uint8)).save(os.path.join(out, "sheet-overlay.png"))
    Image.fromarray(compare.heat(np.abs(a - b).mean(2))).save(os.path.join(out, "sheet-diff.png"))
    json.dump(summary, open(os.path.join(out, "summary.json"), "w"), indent=1)
    print("\ntile          mae    ssim   edge_f1 structure")
    for tid, s in summary.items():
        o = s["overall"]
        print(f"{tid:12s} {o['mae']:6.2f}  {o['ssim']:.3f}  {o['edge_f1']:.3f}   {o['structure']:.3f}")


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) < 3:
        sys.exit(__doc__)
    main(a[0], a[1], a[2], a[3] if len(a) > 3 else os.path.join(HERE, "regions", "sheet.json"))
