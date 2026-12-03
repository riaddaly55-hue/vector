"""Composite lab renders (RGBA, 460x460 window at stage 586,148) over the production backdrop plate
and score the orb disc against the reference with the dashboard comparator's own metrics.

    python3 scripts/visual_qa/core_design/compose.py <plate.png> <render.rgba>... [--out <dir>]

plate.png: canonical.cjs --hide-scene capture (backdrop + HUD without the WebGL scene).
render: <name>.rgba written by render.cjs (raw premultiplied drawing buffer).
Scores use compare.py (same SSIM / edge / structure definitions and the same orb disc) so they are
comparable with the dashboard report's core numbers. Composites are written next to the renders
(or to --out) as <name>-comp.png; a side-by-side <name>-side.png shows reference | composite.
"""
import json, os, sys
import numpy as np
from PIL import Image
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import compare as C

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '../../..'))
REF = os.path.join(ROOT, 'docs/design/reference/hud-dashboard-1600x900.jpg')
SPEC = json.load(open(os.path.join(ROOT, 'scripts/visual_qa/regions/dashboard.json')))
X0, Y0, N = 586, 148, 460

def read_rgba(path):
    return np.frombuffer(open(path, 'rb').read(), np.uint8).reshape(N, N, 4).astype(float)

def composite(plate, render):
    """Browser compositing of a premultiplied canvas: rgb + backdrop * (1 - alpha)."""
    fg = read_rgba(render) if isinstance(render, str) else render
    a = fg[..., 3:4] / 255.0
    bg = plate[Y0:Y0 + N, X0:X0 + N]
    return np.clip(fg[..., :3] + bg * (1 - a), 0, 255)

def score(ref_crop, comp):
    cx, cy, r = SPEC['orb']
    cx, cy = cx - X0, cy - Y0
    yy, xx = np.mgrid[0:N, 0:N]
    disc = np.hypot(xx - cx, yy - cy) < r
    p = C.Pair(ref_crop, comp)
    g = p.metrics(disc)
    a, b = p.la, p.lb
    ba, bb = C.box(a, 2), C.box(b, 2)
    lo_a, lo_b = C.box(a, 40), C.box(b, 40)
    fine = lambda x: float(np.abs(x - C.box(x, 1))[disc].mean())
    return {
        'mae': g['mae'], 'ssim': g['ssim'], 'edge_f1': g['edge_f1'], 'structure': g['structure'],
        'luma_corr': C.corr(ba[disc], bb[disc]), 'lowfreq_corr': C.corr(lo_a[disc], lo_b[disc]),
        'brightness': round(float(b[disc].mean() / a[disc].mean()), 3),
        'contrast': round(float(b[disc].std() / a[disc].std()), 3),
        'fine': round(fine(b) / fine(a), 3),
    }

def main(argv):
    out = None
    if '--out' in argv:
        i = argv.index('--out'); out = argv[i + 1]; argv = argv[:i] + argv[i + 2:]
    plate = C.load(argv[0]).astype(float)
    ref = C.load(REF).astype(float)[Y0:Y0 + N, X0:X0 + N]
    res = {}
    for r in argv[1:]:
        comp = composite(plate, r)
        stem = os.path.splitext(os.path.basename(r))[0]
        d = out or os.path.dirname(r)
        Image.fromarray(np.clip(comp, 0, 255).astype(np.uint8)).save(os.path.join(d, f'{stem}-comp.png'))
        Image.fromarray(np.clip(np.concatenate([ref, comp], 1), 0, 255).astype(np.uint8)).save(os.path.join(d, f'{stem}-side.png'))
        res[stem] = score(ref, comp)
        print(stem, ' '.join(f'{k}={v}' for k, v in res[stem].items()))
    return res

if __name__ == '__main__':
    main(sys.argv[1:])
