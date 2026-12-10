"""Fit a vector model of the home-screen accent bracket to the official reference.

    python -I scripts/visual_qa/home/bracket_fit.py <hud-idle.png> <out.json> [<preview.png>]

The bracket beside the clock in `docs/design/reference/official/hud-idle-1671x941.webp` is a thin golden
line (a diagonal from the top edge into a corner, then horizontal) with an orange glow. It is modelled in
reference pixels (edge convention) as the sum of three layers drawn along the same polyline, each with
colours that vary along the path (piecewise linear between knots, i.e. SVG gradient stops):

- core: a round-capped stroke of width `w`;
- soft: a stroke of width `ws` blurred by `s1`;
- glow: a stroke of width `wg`, shifted by `dlt` towards the inner side (towards the text), blurred by `s2`.

Colours are solved by bounded least squares (0..255, so they are drawable) with a smoothness penalty
`LAMBDA` between neighbouring knots; the geometry and blur parameters by coordinate descent. The clock and
date ink boxes are excluded. The result feeds `frontend/src/components/home/bracketModel.ts` through
`bracket_export.py`. Needs numpy, scipy and Pillow (see scripts/visual_qa/orb/README.md for the venv).
"""

import json
import sys

import numpy as np
from PIL import Image
from scipy.ndimage import gaussian_filter
from scipy.ndimage import shift as nd_shift
from scipy.optimize import lsq_linear

W, H, SS = 348, 92, 4
LAMBDA = 2.0
TEXT_BOXES = [(103, 13, 231, 39), (103, 46, 235, 64)]  # clock and date ink, +2 px
START = dict(a=19.875, b=1.0188, cy=73.225, ex=326.85, w=1.3, s1=0.375, s2=2.41, dlt=1.75, ws=2.75, wg=9.5)
STEPS = dict(a=0.125, b=0.002, cy=0.1, ex=0.125, w=0.1, s1=0.25, s2=0.4, dlt=0.5, ws=0.5, wg=1.0)
POSITIVE = ("w", "s1", "s2", "ws", "wg")

ref = np.asarray(Image.open(sys.argv[1]).convert("RGB")).astype(np.float64)[:H, :W]
mask = np.ones((H, W), bool)
for x0, y0, x1, y1 in TEXT_BOXES:
    mask[y0:y1, x0:x1] = False
ys, xs = np.mgrid[0 : H * SS, 0 : W * SS]
px, py = (xs + 0.5) / SS, (ys + 0.5) / SS


def geometry(p):
    cx = p["a"] + p["b"] * p["cy"]
    d0 = np.array([p["a"] - 3.0 * p["b"], -3.0])
    return d0, np.array([cx, p["cy"]]), np.array([p["ex"], p["cy"]])


def seg_dist(a, b):
    ab = b - a
    t = np.clip(((px - a[0]) * ab[0] + (py - a[1]) * ab[1]) / (ab @ ab), 0, 1)
    return np.hypot(px - (a[0] + t * ab[0]), py - (a[1] + t * ab[1])), t


def knots_for(p):
    d0, c, e = geometry(p)
    ld, lh = np.linalg.norm(c - d0), np.linalg.norm(e - c)
    kd = np.linspace(0, 1, 7)[:-1] * ld
    kh = ld + np.concatenate([np.arange(0, lh - 6, 16.0), [lh]])
    return np.concatenate([kd, kh]), ld


def layer(p, width):
    """One image per knot: stroke coverage of `width` times the knot's hat function along the path."""
    d0, c, e = geometry(p)
    knots, ld = knots_for(p)
    dd, td = seg_dist(d0, c)
    dh, th = seg_dist(c, e)
    on_d = dd < dh
    u = np.where(on_d, td * ld, ld + th * np.linalg.norm(e - c))
    cov = (np.where(on_d, dd, dh) <= width / 2).astype(np.float64)
    out = []
    for k, uk in enumerate(knots):
        lo = knots[k - 1] if k else uk - 1e-6
        hi = knots[k + 1] if k + 1 < len(knots) else uk + 1e-6
        hat = np.clip(np.where(u <= uk, (u - lo) / max(uk - lo, 1e-6), (hi - u) / max(hi - uk, 1e-6)), 0, 1)
        if k == 0:
            hat = np.where(u <= uk, 1.0, hat)
        out.append((cov * hat).reshape(H, SS, W, SS).mean(axis=(1, 3)))
    return np.array(out), knots


def basis(p):
    core, knots = layer(p, p["w"])
    soft = np.array([gaussian_filter(b, p["s1"]) for b in layer(p, p["ws"])[0]])
    d0, c, _ = geometry(p)
    dv = c - d0
    n_diag = np.array([dv[1], -dv[0]]) / np.linalg.norm(dv)
    n_horiz = np.array([0.0, -1.0])
    n_d = 6  # knots on the diagonal
    glow = np.array(
        [
            gaussian_filter(nd_shift(b, (n[1] * p["dlt"], n[0] * p["dlt"]), order=1, mode="constant"), p["s2"])
            for k, b in enumerate(layer(p, p["wg"])[0])
            for n in [n_diag if k < n_d else n_horiz]
        ]
    )
    return np.concatenate([core, soft, glow]), knots


def solve(p):
    m, knots = basis(p)
    nb = len(knots)
    a = m.reshape(len(m), -1)[:, mask.ravel()].T
    smooth = []
    for lay in range(3):
        for k in range(nb - 1):
            row = np.zeros(3 * nb)
            row[lay * nb + k], row[lay * nb + k + 1] = LAMBDA, -LAMBDA
            smooth.append(row)
    aa = np.vstack([a, np.array(smooth)])
    coefs, err, pred = [], 0.0, np.zeros((H, W, 3))
    for ch in range(3):
        y = ref[..., ch][mask]
        x = lsq_linear(aa, np.concatenate([y, np.zeros(len(smooth))]), bounds=(0, 255), method="bvls").x
        coefs.append(x)
        err += float(((a @ x - y) ** 2).sum())
        pred[..., ch] = np.tensordot(x, m, axes=1)
    return err, np.array(coefs).T, knots, pred


def main():
    p = dict(START)
    best = solve(p)[0]
    steps = dict(STEPS)
    for _ in range(2):
        for k in STEPS:
            for _ in range(6):
                improved = False
                for sgn in (1, -1):
                    q = dict(p)
                    q[k] = p[k] + sgn * steps[k]
                    if k in POSITIVE and q[k] <= 0.3:
                        continue
                    e = solve(q)[0]
                    if e < best:
                        best, p, improved = e, q, True
                        break
                if not improved:
                    break
        steps = {k: v / 2 for k, v in steps.items()}
    _, coefs, knots, pred = solve(p)
    resid = np.abs(pred - ref)[mask]
    nb = len(knots)
    _, ld = knots_for(p)
    result = {
        "source": "docs/design/reference/official/hud-idle-1671x941.webp",
        "units": "reference px (1671x941), edge convention",
        "lambda": LAMBDA,
        "params": {k: round(v, 4) for k, v in p.items()},
        "knots": [round(float(k), 3) for k in knots],
        "diagonal_length": round(float(ld), 3),
        "core": coefs[:nb].round(2).tolist(),
        "soft": coefs[nb : 2 * nb].round(2).tolist(),
        "glow": coefs[2 * nb :].round(2).tolist(),
        "mae_fit_region": round(float(resid.mean()), 4),
        "max_abs_error": round(float(resid.max()), 2),
    }
    with open(sys.argv[2], "w") as f:
        json.dump(result, f, indent=1)
    print(json.dumps({k: result[k] for k in ("params", "mae_fit_region", "max_abs_error")}))
    if len(sys.argv) > 3:
        img = np.clip(np.concatenate([ref, pred, np.abs(pred - ref) * 3], 0), 0, 255).astype(np.uint8)
        Image.fromarray(img).resize((W * 3, H * 9), Image.NEAREST).save(sys.argv[3])


if __name__ == "__main__":
    main()
