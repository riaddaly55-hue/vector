"""Compare a live screenshot with its reference image (dashboard, design-sheet tile or close-up).

    python3 scripts/visual_qa/compare.py <reference> <live> <out-prefix> [region-spec.json]

The region spec (default regions/dashboard.json; "-" for none) lists boxes in reference pixels.
Without a spec the whole image is one region. The live image must have the reference size; it is resized
(and a warning is printed) only when it does not.

Per region: MAE (0-255, lower is better), SSIM (luma, 11-tap Gaussian window, standard
constants; 1 = identical), edge F1 (edges = non-maximum-suppressed luma gradients above a fixed
threshold; a live edge matches if a reference edge lies within 2 px and vice versa; 1 = same edge
set) and gradient-structure correlation (blurred gradient magnitude, 0-1, the Round-2 metric that
is kept so results stay comparable with earlier reports).

Groups (dashboard spec): layout (area-weighted panels), panels, typography (text boxes), icons,
navigation (rail + dock), command bar, background, environment lighting (beams + floor),
pedestal, and the Energy Core split into core_geometry (structure, SSIM, edges in the orb disc),
core_material (luma correlation, brightness / contrast / fine-detail ratios, 1.0 = same) and
core_lighting (low-frequency light distribution inside the disc and in the halo ring around it).

None of these numbers is a "percentage of pixel-perfect": each one measures only what is stated.

Retired checks: a spec may list "retired" groups and regions with a reason. They are still computed, so earlier
reports stay comparable, but the report and the printout mark them as not targets. Since Phase C Day 1 the
dashboard spec retires the cyan Energy Core, its pedestal, the environment (beams and floor) and the background
(docs/verification/phase-c-day-1.md); the official Orb is measured by compare_home.py instead. Since Phase C
Day 1.1 the whole interface carries the gold V.E.C.T.O.R. identity, so every remaining group and region of both
specs is retired (docs/verification/phase-c-day-1.1-rebrand.md); brand_check.py measures the identity instead.

Writes <prefix>-side.png, -overlay.png (50 %), -diff.png (heat-map with region boxes),
-edges.png (reference edges red, live green, coincident yellow), -ssim.png (dark = dissimilar),
-core.png (orb close-up strip, dashboard only) and -report.json.
"""
import json, os, sys
import numpy as np
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))

def load(p, size=None):
    im = Image.open(p).convert("RGB")
    if size and im.size != tuple(size):
        print(f"warning: {p} is {im.size}, resized to {tuple(size)}", file=sys.stderr)
        im = im.resize(tuple(size), Image.LANCZOS)
    return np.asarray(im).astype(np.float32)

def luma(a):
    return a[..., 0] * 0.299 + a[..., 1] * 0.587 + a[..., 2] * 0.114

def conv1(a, w, axis):
    r = len(w) // 2
    pad = [(0, 0)] * a.ndim; pad[axis] = (r, r)
    p = np.pad(a, pad, mode="reflect")
    n = a.shape[axis]
    return sum(wi * np.take(p, np.arange(i, i + n), axis=axis) for i, wi in enumerate(w))

GAUSS = np.exp(-0.5 * (np.arange(-5, 6) / 1.5) ** 2); GAUSS /= GAUSS.sum()

def gblur(a):
    return conv1(conv1(a, GAUSS, 0), GAUSS, 1)

def ssim_map(a, b):
    c1, c2 = (0.01 * 255) ** 2, (0.03 * 255) ** 2
    ma, mb = gblur(a), gblur(b)
    va, vb, cov = gblur(a * a) - ma * ma, gblur(b * b) - mb * mb, gblur(a * b) - ma * mb
    return ((2 * ma * mb + c1) * (2 * cov + c2)) / ((ma * ma + mb * mb + c1) * (va + vb + c2))

def grad(g):
    gx = np.zeros_like(g); gy = np.zeros_like(g)
    gx[:, 1:-1] = g[:, 2:] - g[:, :-2]
    gy[1:-1, :] = g[2:, :] - g[:-2, :]
    return gx, gy

def box(a, k=3):
    out = a.copy()
    for _ in range(k):
        out = (out + np.roll(out, 1, 0) + np.roll(out, -1, 0) + np.roll(out, 1, 1) + np.roll(out, -1, 1)) / 5
    return out

def edges(g, thr=18.0):
    """Thin edges: gradient magnitude above thr that is a local maximum across the edge."""
    gx, gy = grad(conv1(conv1(g, [0.25, 0.5, 0.25], 0), [0.25, 0.5, 0.25], 1))
    m = np.hypot(gx, gy)
    ang = (np.round(np.arctan2(gy, gx) / (np.pi / 4)) % 4).astype(int)
    keep = np.zeros_like(m, bool)
    for d, (dy, dx) in enumerate([(0, 1), (1, 1), (1, 0), (1, -1)]):
        n1 = np.roll(m, (dy, dx), (0, 1)); n2 = np.roll(m, (-dy, -dx), (0, 1))
        keep |= (ang == d) & (m >= n1) & (m >= n2)
    return keep & (m > thr)

def dilate(e, r=2):
    out = e.copy()
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            if dy * dy + dx * dx <= r * r:
                out |= np.roll(e, (dy, dx), (0, 1))
    return out

class Pair:
    def __init__(self, ref, shot):
        self.ref, self.shot = ref, shot
        self.la, self.lb = luma(ref), luma(shot)
        self.ssim = ssim_map(self.la, self.lb)
        self.ea, self.eb = edges(self.la), edges(self.lb)
        self.da, self.db = dilate(self.ea), dilate(self.eb)
        ga, gb = grad(self.la), grad(self.lb)
        self.sa, self.sb = box(np.hypot(*ga)), box(np.hypot(*gb))
        self.diff = np.abs(ref - shot).mean(2)

    def metrics(self, m):
        if not m.any():
            return None
        x, y = self.sa[m] - self.sa[m].mean(), self.sb[m] - self.sb[m].mean()
        d = np.sqrt((x * x).sum() * (y * y).sum())
        na, nb = int(self.ea[m].sum()), int(self.eb[m].sum())
        prec = float((self.eb & self.da)[m].sum() / nb) if nb else 0.0
        rec = float((self.ea & self.db)[m].sum() / na) if na else 0.0
        return {
            "mae": round(float(self.diff[m].mean()), 2),
            "ssim": round(float(self.ssim[m].mean()), 3),
            "edge_f1": round(2 * prec * rec / (prec + rec), 3) if prec + rec else 0.0,
            "edge_precision": round(prec, 3), "edge_recall": round(rec, 3),
            "structure": round(float((x * y).sum() / d) if d > 0 else 0.0, 3),
            "luma_ref": round(float(self.la[m].mean()), 1), "luma_live": round(float(self.lb[m].mean()), 1),
        }

def rect_mask(shape, boxes):
    m = np.zeros(shape, bool)
    for x0, y0, x1, y1 in boxes:
        m[max(0, y0):y1, max(0, x0):x1] = True
    return m

def corr(a, b):
    x, y = a - a.mean(), b - b.mean()
    d = np.sqrt((x * x).sum() * (y * y).sum())
    return round(float((x * y).sum() / d), 3) if d > 0 else 0.0

def core_groups(p, spec, shape):
    cx, cy, r = spec["orb"]
    yy, xx = np.mgrid[0:shape[0], 0:shape[1]]
    rr = np.hypot(xx - cx, yy - cy)
    disc = rr < r
    panels = rect_mask(shape, [spec["regions"][k] for k in spec["layout"]])
    halo = (rr >= r) & (rr < r * 1.35) & ~panels
    a, b = p.la, p.lb
    ba, bb = box(a, 2), box(b, 2)
    fine = lambda g: float(np.abs(g - box(g, 1))[disc].mean())
    lo_a, lo_b = box(a, 40), box(b, 40)
    g = p.metrics(disc)
    return disc, halo, {
        "core_geometry": {"structure": g["structure"], "ssim": g["ssim"], "edge_f1": g["edge_f1"], "mae": g["mae"]},
        "core_material": {
            "luma_corr": corr(ba[disc], bb[disc]),
            "brightness_ratio": round(float(b[disc].mean() / a[disc].mean()), 3),
            "contrast_ratio": round(float(b[disc].std() / a[disc].std()), 3),
            "fine_detail_ratio": round(fine(b) / fine(a), 3),
        },
        "core_lighting": {
            "disc_lowfreq_corr": corr(lo_a[disc], lo_b[disc]),
            "halo_lowfreq_corr": corr(lo_a[halo], lo_b[halo]),
            "halo_brightness_ratio": round(float(b[halo].mean() / a[halo].mean()), 3),
        },
    }

def heat(diff):
    h = np.clip(diff * 3, 0, 255).astype(np.uint8)
    return np.stack([h, (h * 0.4).astype(np.uint8), 255 - h], 2)

def main(ref_p, shot_p, prefix, spec_p=None):
    spec = json.load(open(spec_p)) if spec_p else None
    ref = load(ref_p)
    shot = load(shot_p, (ref.shape[1], ref.shape[0]))
    shape = ref.shape[:2]
    p = Pair(ref, shot)
    full = np.ones(shape, bool)
    report = {"reference": os.path.basename(ref_p), "live": os.path.basename(shot_p), "size": [shape[1], shape[0]],
              "overall": p.metrics(full), "regions": {}, "groups": {}}
    regions = spec["regions"] if spec else {}
    retired = spec.get("retired", {}) if spec else {}
    if retired:
        report["retired"] = retired
    for k, bx in regions.items():
        report["regions"][k] = p.metrics(rect_mask(shape, [bx]))
    if spec and "orb" in spec:
        disc, halo, cg = core_groups(p, spec, shape)
        R = lambda names: rect_mask(shape, [regions[n] for n in names])
        panels = R(spec["layout"])
        env = rect_mask(shape, spec["environment"]) & ~R(spec["exclude_from_environment"]) & ~disc
        ped = R(["pedestal"])
        g = report["groups"]
        areas = {k: (regions[k][2] - regions[k][0]) * (regions[k][3] - regions[k][1]) for k in spec["layout"]}
        tot = sum(areas.values())
        g["layout"] = {m: round(sum(report["regions"][k][m] * areas[k] for k in spec["layout"]) / tot, 3) for m in ("mae", "ssim", "edge_f1", "structure")}
        g["panels"] = p.metrics(R(spec["panels"]))
        g["typography"] = p.metrics(rect_mask(shape, spec["text"]))
        g["icons"] = p.metrics(rect_mask(shape, spec["icons"]))
        g["navigation"] = p.metrics(R(spec["navigation"]))
        g["command_bar"] = report["regions"]["command_bar"]
        g["background"] = p.metrics(~(panels | disc | ped | env))
        g["environment_lighting"] = p.metrics(env)
        g["pedestal"] = report["regions"]["pedestal"]
        g["core"] = p.metrics(disc)
        g["lighting_r2"] = p.metrics(~(disc | ped | panels))  # Round-2 "lighting" group, kept for history
        g.update(cg)
        x0, y0, x1, y1 = spec["core_window"]
        r, s = ref[y0:y1, x0:x1], shot[y0:y1, x0:x1]
        Image.fromarray(np.concatenate([r, s, (r + s) / 2, heat(np.abs(r - s).mean(2))], 1).astype(np.uint8)).save(f"{prefix}-core.png")
    Image.fromarray(np.concatenate([ref, shot], 1).astype(np.uint8)).save(f"{prefix}-side.png")
    Image.fromarray(((ref + shot) / 2).astype(np.uint8)).save(f"{prefix}-overlay.png")
    im = Image.fromarray(heat(p.diff)); d = ImageDraw.Draw(im)
    for k, (x0, y0, x1, y1) in regions.items():
        d.rectangle([x0, y0, x1, y1], outline=(255, 255, 255)); d.text((x0 + 4, y0 + 2), f"{k} {report['regions'][k]['mae']}", fill=(255, 255, 255))
    im.save(f"{prefix}-diff.png")
    e = np.zeros(ref.shape, np.uint8)
    e[p.ea] = (255, 60, 60); e[p.eb] = (60, 255, 90); e[p.ea & p.db] = (255, 230, 60); e[p.eb & p.da] = (255, 230, 60)
    Image.fromarray(e).save(f"{prefix}-edges.png")
    Image.fromarray((np.clip(p.ssim, 0, 1) * 255).astype(np.uint8)).save(f"{prefix}-ssim.png")
    json.dump(report, open(f"{prefix}-report.json", "w"), indent=1)
    fmt = lambda v: " ".join(f"{m}={v[m]}" for m in ("mae", "ssim", "edge_f1", "structure") if m in v) if "mae" in v else json.dumps(v)
    tag = lambda kind, k: "  (retired: not a target)" if k in retired.get(kind, []) else ""
    print("overall", fmt(report["overall"]))
    for k, v in report["groups"].items():
        print(f"  [{k}] {fmt(v)}{tag('groups', k)}")
    for k, v in report["regions"].items():
        print(f"  {k:16s} {fmt(v)}  luma ref/live {v['luma_ref']}/{v['luma_live']}{tag('regions', k)}")
    if retired:
        print("retired:", retired.get("reason", ""))

if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) < 3:
        sys.exit(__doc__)
    spec = a[3] if len(a) > 3 else os.path.join(HERE, "regions", "dashboard.json")
    main(a[0], a[1], a[2], None if spec == "-" else spec)
