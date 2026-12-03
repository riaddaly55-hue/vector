"""Compare a HUD screenshot with the reference at 1600x900.

Outputs side-by-side, 50 % overlay and diff heat-map images plus a JSON report with
per-region mean absolute error (0-255, lower is better) and a gradient-structure
similarity (0-1, higher is better) that is less sensitive to small colour shifts.

Energy Core split: "core_geometry" = gradient-structure inside the orb disc (where folds,
cusps and edges sit); "core_material" = blurred luminance correlation (light distribution),
brightness ratio, contrast ratio and fine-detail ratio (stipple / sparkle energy, 1.0 = same).

Grouped results: "core" (orb disc), "pedestal", "lighting" (every stage pixel outside the
panels, orb and pedestal: beams, haze, floor, reflections) and "layout" (area-weighted over
the panel regions). Also writes a core close-up strip: reference | live | overlay | heat-map.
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

ORB = (816, 378, 222)
CORE_WINDOW = (586, 148, 1046, 608)
LAYOUT = ["top_bar", "rail", "system", "activity", "modules", "intelligence", "tasks", "knowledge_graph", "command_bar", "dock"]

def masks():
    yy, xx = np.mgrid[0:900, 0:1600]
    core = np.hypot(xx - ORB[0], yy - ORB[1]) < ORB[2]
    x0, y0, x1, y1 = REGIONS["pedestal"]
    ped = (xx >= x0) & (xx < x1) & (yy >= y0) & (yy < y1)
    panels = np.zeros_like(core)
    for k in LAYOUT:
        x0, y0, x1, y1 = REGIONS[k]
        panels |= (xx >= x0) & (xx < x1) & (yy >= y0) & (yy < y1)
    return {"core": core, "pedestal": ped, "lighting": ~(core | ped | panels)}

def masked(ref, shot, m):
    ga = blur(grad(ref.mean(2)))[m]; gb = blur(grad(shot.mean(2)))[m]
    ga = ga - ga.mean(); gb = gb - gb.mean()
    d = np.sqrt((ga * ga).sum() * (gb * gb).sum())
    return {"mae": round(float(np.abs(ref - shot).mean(2)[m].mean()), 2),
            "structure": round(float((ga * gb).sum() / d) if d > 0 else 0.0, 3),
            "mean_luma_ref": round(float(ref.mean(2)[m].mean()), 1), "mean_luma_shot": round(float(shot.mean(2)[m].mean()), 1)}

def core_split(ref, shot, m):
    a, b = ref.mean(2), shot.mean(2)
    ba, bb = blur(a, 2), blur(b, 2)
    x, y = ba[m] - ba[m].mean(), bb[m] - bb[m].mean()
    luma_corr = float((x * y).sum() / np.sqrt((x * x).sum() * (y * y).sum()))
    fine = lambda g: float(np.abs(g - blur(g, 1))[m].mean())
    return {
        "core_geometry": {"structure": masked(ref, shot, m)["structure"]},
        "core_material": {
            "luma_corr": round(luma_corr, 3),
            "brightness_ratio": round(float(b[m].mean() / a[m].mean()), 3),
            "contrast_ratio": round(float(b[m].std() / a[m].std()), 3),
            "fine_detail_ratio": round(fine(b) / fine(a), 3),
        },
    }

def heatmap(diff):
    heat = np.clip(diff * 3, 0, 255).astype(np.uint8)
    return np.stack([heat, (heat * 0.4).astype(np.uint8), 255 - heat], 2)

def main(ref_p, shot_p, prefix):
    ref, shot = load(ref_p), load(shot_p)
    diff = np.abs(ref - shot).mean(2)
    report = {"overall": {"mae": round(float(diff.mean()), 2), "structure": round(structure(ref, shot), 3)}, "regions": {}}
    for k, (x0, y0, x1, y1) in REGIONS.items():
        r, s = ref[y0:y1, x0:x1], shot[y0:y1, x0:x1]
        report["regions"][k] = {"mae": round(float(np.abs(r - s).mean()), 2), "structure": round(structure(r, s), 3),
                                 "mean_luma_ref": round(float(r.mean()), 1), "mean_luma_shot": round(float(s.mean()), 1)}
    ms = masks()
    report["groups"] = {k: masked(ref, shot, m) for k, m in ms.items()}
    report["groups"].update(core_split(ref, shot, ms["core"]))
    areas = {k: (REGIONS[k][2] - REGIONS[k][0]) * (REGIONS[k][3] - REGIONS[k][1]) for k in LAYOUT}
    tot = sum(areas.values())
    report["groups"]["layout"] = {m: round(sum(report["regions"][k][m] * areas[k] for k in LAYOUT) / tot, 3) for m in ("mae", "structure")}
    x0, y0, x1, y1 = CORE_WINDOW
    r, sh = ref[y0:y1, x0:x1], shot[y0:y1, x0:x1]
    strip = np.concatenate([r, sh, (r + sh) / 2, heatmap(np.abs(r - sh).mean(2))], 1).astype(np.uint8)
    Image.fromarray(strip).save(f"{prefix}-core.png")
    Image.fromarray(np.concatenate([ref, shot], 1).astype(np.uint8)).save(f"{prefix}-side.png")
    Image.fromarray(((ref + shot) / 2).astype(np.uint8)).save(f"{prefix}-overlay.png")
    im = Image.fromarray(heatmap(diff)); d = ImageDraw.Draw(im)
    for k, (x0, y0, x1, y1) in REGIONS.items():
        d.rectangle([x0, y0, x1, y1], outline=(255, 255, 255)); d.text((x0 + 4, y0 + 2), f"{k} {report['regions'][k]['mae']}", fill=(255, 255, 255))
    im.save(f"{prefix}-diff.png")
    json.dump(report, open(f"{prefix}-report.json", "w"), indent=1)
    print(json.dumps(report["overall"]), *(f"\n  [{k}] {json.dumps(v)}" for k, v in report["groups"].items()), *(f"\n  {k:16s} mae={v['mae']:6.2f} struct={v['structure']:.3f} luma ref/shot={v['mean_luma_ref']}/{v['mean_luma_shot']}" for k, v in report["regions"].items()))

if __name__ == "__main__":
    main(*sys.argv[1:4])
