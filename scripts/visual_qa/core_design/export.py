"""Write the fold sheets of the Energy Core: frontend/src/components/core/foldData.ts (+ folds.json).

    python3 export.py [--gains <fit.json>] [--json <folds.json>]

Geometry comes from design.py (traced fold lines, stage px) and SHEETS below (which side of each
line the sheet lies on, how far it spreads, its depth inside the sphere and how fast it turns
towards the viewer). Brightness (gain / halo / dots per sheet) comes from fit_gains.py when
--gains is given, otherwise from the starting values below.
"""
import json, os, sys
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import design

ROOT = os.path.abspath(os.path.join(HERE, '../../..'))
OUT_TS = os.path.join(ROOT, 'frontend/src/components/core/foldData.ts')

# name -> list of sheets (side, width px, depth, lift, gain, dots)
#   side +1: the sheet lies to the screen-left of the line's direction of travel, -1: to the right
#   depth: fraction of the sphere's half-depth at the fold line (-1 back .. +1 front)
#   lift: depth gained across the sheet relative to its width (larger = the bright fold is wider)
SHEETS = {
    'S':      [(+1, 58, 0.15, 1.0, 1.00, 1.0), (-1, 70, 0.15, 1.0, 0.45, 0.8)],
    'Bup':    [(-1, 22, 0.45, 0.8, 1.00, 0.6), (+1, 95, 0.40, 1.1, 0.40, 1.0)],
    'B15':    [(+1, 40, 0.30, 1.0, 0.45, 0.6)],
    'Twist':  [(-1, 16, 0.50, 0.8, 0.90, 0.4)],
    'D4':     [(+1, 26, 0.10, 1.0, 0.75, 0.7)],
    'R6':     [(-1, 30, -0.20, 1.0, 0.60, 0.7)],
    'Top':    [(-1, 85, -0.30, 1.0, 0.55, 1.0)],
    'UL8':    [(-1, 60, -0.10, 1.0, 0.55, 1.0)],
    'UL18':   [(+1, 30, -0.30, 1.0, 0.55, 0.7)],
    'F9':     [(-1, 50, 0.20, 1.0, 0.70, 0.9)],
    'F7':     [(-1, 70, 0.00, 1.0, 0.80, 1.0), (+1, 55, 0.00, 1.0, 0.40, 0.8)],
    'CuspLo': [(+1, 30, 0.10, 1.0, 0.80, 0.7)],
    'Eye':    [(+1, 25, 0.10, 1.0, 0.60, 0.6)],
    'V10':    [(-1, 25, -0.10, 1.0, 0.55, 0.6)],
    'Bot':    [(+1, 60, -0.30, 1.0, 0.70, 1.0)],
    'FL14':   [(+1, 25, 0.00, 1.0, 0.60, 0.6)],
    'FL27':   [(+1, 20, 0.00, 1.0, 0.60, 0.6)],
    'L17':    [(+1, 20, -0.20, 1.0, 0.45, 0.5)],
    'L26':    [(+1, 20, -0.20, 1.0, 0.45, 0.5)],
    'L24':    [(+1, 20, -0.20, 1.0, 0.40, 0.5)],
}

BULGE = float(os.environ.get('VX_BULGE', '0.35'))
PINCH = (800, 361)     # the band's two edges touch here (twisted ribbon)
TWIST = (962, 266)     # the band turns over at the upper right
CUSP_TOP = (952, 341)  # the swallowtail's upper branch meets the S arc

def lenses(c):
    """Closed sheets between two fold lines: name -> (P, Q, depthP, depthQ, bulge, dots).
    depth: fraction of the sphere's half-depth at each edge; bulge: how far the sheet bows
    between its edges, times its local image width (+ towards the viewer, - away)."""
    cut, chain, pts = design.cut, design.chain, design.pts
    left = tuple(c['BupExt'][0])
    a0, a1 = design.angle(left), design.angle((962, 232))  # -175 -> -45 deg: over the top
    return {
        'LeftLobe': (cut(c['S'], None, PINCH), cut(c['BupExt'], None, PINCH), 0.25, 0.25, BULGE, 1.0),
        'RightLobe': (cut(c['S'], PINCH, None), chain(cut(c['BupExt'], PINCH, TWIST), cut(c['D4'], TWIST, None)), -0.2, -0.2, BULGE, 1.0),
        'Dome': (cut(c['BupExt'], None, TWIST), design.rim_arc(a0, a1), 0.0, -0.3, -BULGE, 1.0),
        'Middle': (chain(c['F9'], cut(c['S'], tuple(c['F9'][-1]), CUSP_TOP)), chain(c['F7'], c['CuspUp']), 0.1, 0.1, -BULGE, 1.0),
        'Bowl': (chain(c['F7'], c['CuspLo'], pts(985, 522, 1005, 505, 1020, 485, 1030, 455, 1032, 430)), c['BowlOut'], -0.3, -0.3, BULGE, 1.0),
    }

def decimate(p, step=6.0):
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(p, axis=0).T))]
    n = max(2, int(round(s[-1] / step)) + 1)
    t = np.linspace(0, s[-1], n)
    return np.c_[np.interp(t, s, p[:, 0]), np.interp(t, s, p[:, 1])]

flat = lambda p: [round(float(v), 1) for xy in decimate(np.asarray(p, float)) for v in xy]

def folds(gains=None):
    """Sheets as dicts (the TS `Fold` shape): closed lens sheets (stipple) first, then the one-sided
    fold sheets for the remaining lines (light only: a one-sided sheet ends in a cut edge, which
    would show if it carried stipple). gains: {name: {gain, halo, dots[, gainQ, haloQ]}}."""
    curves = design.build()
    out = []
    for name, (P, Q, dp, dq, bulge, dots) in lenses(curves).items():
        out.append({'name': name, 'side': 1, 'width': 0, 'depth': dp, 'lift': 0, 'gain': 1.0, 'body': 0.0, 'halo': 1.0,
                    'dots': dots, 'pts': flat(P), 'q': flat(Q), 'depthQ': dq, 'bulge': bulge, 'gainQ': 1.0, 'haloQ': 1.0})
    for name, sheets in SHEETS.items():
        for k, (side, w, depth, lift, gain, dots) in enumerate(sheets):
            out.append({'name': f'{name}#{k}', 'side': side, 'width': w, 'depth': depth, 'lift': lift,
                        'gain': gain, 'body': 0.0, 'halo': gain, 'dots': 0, 'pts': flat(curves[name])})
    for f in out:
        if gains and f['name'] in gains:
            f.update({k2: round(float(v), 4) for k2, v in gains[f['name']].items()})
    return out

DEFAULT_LOOK = {'shade': [1, 12, 1, 1], 'glowPx': 5, 'shell': [0.3, 0.0, 6.0, 0.0], 'points': 0.0, 'absorb': 0.62}

def write_ts(fs, path=OUT_TS, note='', look=None):
    look = {**DEFAULT_LOOK, **(look or {})}
    lines = []
    for f in fs:
        pts = ', '.join(f'{v:.1f}' for v in f['pts'])
        lens = ''
        if 'q' in f:
            q = ', '.join(f'{v:.1f}' for v in f['q'])
            lens = f', depthQ: {f["depthQ"]}, bulge: {f["bulge"]}, gainQ: {f["gainQ"]}, haloQ: {f["haloQ"]}, q: [{q}]'
        lines.append(f'  {{ name: "{f["name"]}", side: {f["side"]}, width: {f["width"]}, depth: {f["depth"]}, lift: {f["lift"]}, '
                     f'gain: {f["gain"]}, body: {f.get("body", 0)}, halo: {f["halo"]}, dots: {f["dots"]}{lens}, pts: [{pts}] }},')
    src = ('// Generated by scripts/visual_qa/core_design/export.py from the fold lines traced on the reference\n'
           '// (stage px) and the fitted sheet brightness' + (f' ({note})' if note else '') + '. Do not edit by hand.\n'
           'import type { Fold, FoldLook } from "./folds";\n\n'
           '/** Material of the orb with these folds: fold shade (gain, density cap, glow gain, stipple gain),\n'
           ' * glow width px, glass shell (rim gain, body gain, rim power, inner glow), surface points, glass\n'
           ' * body opacity. */\n'
           'export const FOLD_LOOK: FoldLook = '
           + json.dumps({k: [round(float(x), 4) for x in v] if isinstance(v, list) else round(float(v), 4) for k, v in look.items()}).replace('"', '') + ';\n\n'
           'export const REFERENCE_FOLDS: Fold[] = [\n' + '\n'.join(lines) + '\n];\n')
    open(path, 'w').write(src)

if __name__ == '__main__':
    a = sys.argv[1:]
    fit = json.load(open(a[a.index('--gains') + 1])) if '--gains' in a else None
    gains = fit['folds'] if fit else None
    fs = folds(gains)
    if '--json' in a:
        json.dump(fs, open(a[a.index('--json') + 1], 'w'))
    look = None
    if fit:
        look = {'shade': [1, fit.get('cap', 12), 1, 1], 'shell': fit['shell'], 'points': fit['points'], 'absorb': fit['absorb']}
    write_ts(fs, note='fit_gains.py' if gains else 'starting values', look=look)
    print(len(fs), 'sheets ->', OUT_TS)
