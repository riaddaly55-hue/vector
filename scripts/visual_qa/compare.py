"""Compare a HUD screenshot with the reference at 1600x900.

Outputs side-by-side, 50 % overlay and diff heat-map images plus a JSON report with
per-region mean absolute error (0-255, lower is better) and a gradient-structure
similarity (0-1, higher is better) that is less sensitive to small colour shifts.
"""
import json, sys
import numpy as np
from PIL import Image, ImageDraw, ImageFont

REGIONS = {
    "top_bar": (100, 10, 1600, 66),
    "rail": (20, 110, 160, 620),
    "system": (167, 119, 502, 285),
    "activity": (167, 307, 502, 438),
    "modules": (167, 459, 502, 647),
    "energy_core": (560, 130, 1080, 620),
    "pedestal": (500, 620, 1120, 700),
    "intelligence": (1152, 119, 1557, 255),
    "tasks": (1152, 272, 1557, 450),
    "knowledge_graph": (1152, 467, 1562, 650),
    "command_bar": (360, 700, 1255, 786),
    "dock": (240, 825, 1460, 880),
}

def load(p):
    return np.asarray(Image.open(p).convert("RGB").resize((1600, 900), Image.LANCZOS)).astype(np.float32)

def grad(g):
    gx = np.zeros_like(g); gy = np.zeros_like(g)
    gx[:, 1:-1] = g[:, 2:] - g[:, :-2]
    gy[1:-1, :] = g[2:, :] - g[:-2, :]
    return np.hypot(gx, gy)

def blur(a, k=3):
    out = a.copy()
    for _ in range(k):
        out = (out + np.roll(out, 1, 0) + np.roll(out, -1, 0) + np.roll(out, 1, 1) + np.roll(out, -1, 1)) / 5
    return out

def structure(a, b):
    ga = blur(grad(a.mean(2))); gb = blur(grad(b.mean(2)))
    ga -= ga.mean(); gb -= gb.mean()
    d = np.sqrt((ga * ga).sum() * (gb * gb).sum())
    return float((ga * gb).sum() / d) if d > 0 else 0.0

def main(ref_p, shot_p, prefix):
    ref, shot = load(ref_p), load(shot_p)
    diff = np.abs(ref - shot).mean(2)
    report = {"overall": {"mae": round(float(diff.mean()), 2), "structure": round(structure(ref, shot), 3)}, "regions": {}}
    for k, (x0, y0, x1, y1) in REGIONS.items():
        r, s = ref[y0:y1, x0:x1], shot[y0:y1, x0:x1]
        report["regions"][k] = {"mae": round(float(np.abs(r - s).mean()), 2), "structure": round(structure(r, s), 3),
                                 "mean_luma_ref": round(float(r.mean()), 1), "mean_luma_shot": round(float(s.mean()), 1)}
    Image.fromarray(np.concatenate([ref, shot], 1).astype(np.uint8)).save(f"{prefix}-side.png")
    Image.fromarray(((ref + shot) / 2).astype(np.uint8)).save(f"{prefix}-overlay.png")
    heat = np.clip(diff * 3, 0, 255).astype(np.uint8)
    hm = np.stack([heat, (heat * 0.4).astype(np.uint8), 255 - heat], 2)
    im = Image.fromarray(hm); d = ImageDraw.Draw(im)
    for k, (x0, y0, x1, y1) in REGIONS.items():
        d.rectangle([x0, y0, x1, y1], outline=(255, 255, 255)); d.text((x0 + 4, y0 + 2), f"{k} {report['regions'][k]['mae']}", fill=(255, 255, 255))
    im.save(f"{prefix}-diff.png")
    json.dump(report, open(f"{prefix}-report.json", "w"), indent=1)
    print(json.dumps(report["overall"]), *(f"\n  {k:16s} mae={v['mae']:6.2f} struct={v['structure']:.3f} luma ref/shot={v['mean_luma_ref']}/{v['mean_luma_shot']}" for k, v in report["regions"].items()))

if __name__ == "__main__":
    main(*sys.argv[1:4])
