"""Solve the accent bracket's stop colours against the reference with Chromium-rendered bases.

    python -I scripts/visual_qa/home/bracket_browser_fit.py <bases.json> scripts/visual_qa/home/bracket-fit.json \
        scripts/visual_qa/home/bracket-fit.json
    python3 scripts/visual_qa/home/bracket_export.py scripts/visual_qa/home/bracket-fit.json \
        frontend/src/components/home/bracketModel.ts

<bases.json> comes from bracket_bases.cjs. The geometry (line positions, widths, blur, knots) of the input
fit is kept; only the 3 x 22 knot colours are re-solved, per channel, by bounded least squares (0..255, so
every colour is drawable) with the same smoothness penalty and text mask as bracket_fit.py, but with the
browser's own rendering of each knot as the basis. The rendering is linear in the colours (see
bracket_bases.cjs), so the solution is what Chromium will draw, up to 8-bit rounding.
"""

import base64
import json
import sys

import numpy as np
from PIL import Image
from scipy.optimize import lsq_linear

REF = "docs/design/reference/official/hud-idle-1671x941.webp"
LAMBDA = 2.0
TEXT_BOXES = [(103, 13, 231, 39), (103, 46, 235, 64)]  # as bracket_fit.py: clock and date ink, +2 px
LAYERS = ("glow", "soft", "core")


def main() -> None:
    bases_p, fit_in, fit_out = sys.argv[1:4]
    data = json.load(open(bases_p))
    w, h = data["width"], data["height"]
    img = lambda b64: np.frombuffer(base64.b64decode(b64), np.uint8).reshape(h, w).astype(np.float64)  # noqa: E731
    black = img(data["black"])
    if black.max() > 0:
        sys.exit(f"the bracket area is not black with every stop black (max {black.max()}): something else is drawn there")
    fit = json.load(open(fit_in))
    ref = np.asarray(Image.open(REF).convert("RGB")).astype(np.float64)[:h, :w]
    mask = np.ones((h, w), bool)
    for x0, y0, x1, y1 in TEXT_BOXES:
        mask[y0:y1, x0:x1] = False
    cols = [img(b) / 255.0 for layer in LAYERS for b in data["bases"][layer]]
    nb = len(data["bases"][LAYERS[0]])
    m = np.array(cols)
    a = m.reshape(len(m), -1)[:, mask.ravel()].T
    smooth = []
    for lay in range(len(LAYERS)):
        for k in range(nb - 1):
            row = np.zeros(len(LAYERS) * nb)
            row[lay * nb + k], row[lay * nb + k + 1] = LAMBDA, -LAMBDA
            smooth.append(row)
    aa = np.vstack([a, np.array(smooth)])
    coefs, pred = [], np.zeros((h, w, 3))
    for ch in range(3):
        y = ref[..., ch][mask]
        x = lsq_linear(aa, np.concatenate([y, np.zeros(len(smooth))]), bounds=(0, 255), method="bvls").x
        coefs.append(x)
        pred[..., ch] = np.tensordot(x, m, axes=1)
    coefs = np.array(coefs).T  # (layers * knots, 3)
    resid = np.abs(np.clip(pred, 0, 255) - ref)[mask]
    for i, layer in enumerate(LAYERS):
        fit[layer] = [[round(float(v), 3) for v in c] for c in coefs[i * nb : (i + 1) * nb]]
    fit["colours_solved_with"] = "Chromium-rendered bases (scripts/visual_qa/home/bracket_bases.cjs)"
    fit["mae_fit_region"] = round(float(resid.mean()), 4)
    fit["max_abs_error"] = round(float(resid.max()), 2)
    json.dump(fit, open(fit_out, "w"), indent=1)
    print(json.dumps({"mae_fit_region": fit["mae_fit_region"], "max_abs_error": fit["max_abs_error"], "knots": nb}))


if __name__ == "__main__":
    main()
