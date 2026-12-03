"""Fit the brightness of the Energy Core's light to the reference by non-negative least squares.

    python3 fit_gains.py <plate.png> <workdir> [--cap 12] [--rim-power 6] [--absorb 0.62]
                         [--lambda 0.01] [--l1 <irls iterations>] [--dots 0.5,1,2,3] [--no-build]

Every light layer of the orb (fold sheets, glass shell, surface points) is pure emitted light:
it adds to the canvas colour and leaves alpha to the glass body. The composited image is therefore
linear in each gain, so one basis render per component is enough:

    composite = static + sum_k c_k * B_k,   c_k >= 0

static: the atmosphere behind the orb and the glass body over the production backdrop plate;
B_k: one sheet's fold light (per edge for a lens), its face light or its glow, or the shell's rim /
body / inner glow, or the points. The fit minimises the squared luma error against the reference inside the orb disc
(2x2-averaged, plus a small ridge term). Geometry is NOT fitted here: it is fixed by the traced
fold lines (design.py / export.py SHEETS).

Writes <workdir>/fit.json ({"folds": {name: {gain, halo, dots}}, "shell": [...], "points": g, ...}),
renders the fitted orb and scores it with compose.py.
"""
import json, os, subprocess, sys
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import compose, export

ROOT = os.path.abspath(os.path.join(HERE, '../../..'))
N = compose.N
HG, SG, PG, BG = 0.15, 0.5, 1.0, 0.1   # basis gains for halo, shell terms, points, sheet face (keep renders in 8-bit range)

def arg(a, name, default):
    return type(default)(a[a.index(name) + 1]) if name in a else default

def render(jobs, work, build):
    path = os.path.join(work, 'jobs.json')
    json.dump(jobs, open(path, 'w'))
    cmd = ['node', os.path.join(HERE, 'render.cjs'), path, work] + ([] if build else ['--no-build'])
    subprocess.run(cmd, check=True, cwd=ROOT, stdout=subprocess.DEVNULL)

def look(cap, shell, points):
    # orb.setLook: [fold gain, density cap, halo gain, stipple gain, -, -, -, shell(4), points]
    return [1, cap, 1, 1, 0, 0, 0, *shell, points]

def nnls(A, b, iters=None):
    """Lawson-Hanson non-negative least squares."""
    m, n = A.shape
    x = np.zeros(n); P = np.zeros(n, bool)
    w = A.T @ (b - A @ x)
    for _ in range(iters or 3 * n):
        if P.all() or w[~P].max() <= 1e-10:
            break
        j = np.argmax(np.where(P, -np.inf, w)); P[j] = True
        while True:
            z = np.zeros(n)
            z[P] = np.linalg.lstsq(A[:, P], b, rcond=None)[0]
            if (z[P] > 0).all():
                x = z; break
            neg = P & (z <= 0)
            alpha = np.min(x[neg] / (x[neg] - z[neg]))
            x = x + alpha * (z - x)
            P &= x > 1e-12
        w = A.T @ (b - A @ x)
    return x

def main(a):
    plate_p, work = a[0], os.path.abspath(a[1])
    os.makedirs(work, exist_ok=True)
    power = arg(a, '--cap', 12.0); rimp = arg(a, '--rim-power', 6.0); absorb = arg(a, '--absorb', 0.62)
    lam = arg(a, '--lambda', 0.01); irls = arg(a, '--l1', 0); sigma = arg(a, '--blur', 0.0)
    sheets = export.folds()
    if '--lenses-only' in a:  # closed sheets only: no open fold strips
        sheets = [f for f in sheets if 'q' in f]
    zero = lambda f, **kw: {**f, 'gain': 0, 'body': 0, 'halo': 0, 'dots': 0, **kw}
    jobs = [{'out': 'static.png', 'folds': [], 'lookFull': look(power, [0, 0, rimp, 0], 0), 'absorb': absorb}]
    names = []
    for f in sheets:
        # a one-sided sheet ends in an open edge, so it carries fold light and glow only
        comps = [('gain', {'gain': 1}, 1.0), ('halo', {'halo': HG}, HG)]
        if 'q' in f:  # lens: each edge has its own fold and glow
            comps = [('gain', {'gain': 1, 'gainQ': 0}, 1.0), ('gainQ', {'gain': 0, 'gainQ': 1}, 1.0), ('body', {'body': BG}, BG),
                     ('halo', {'halo': HG, 'haloQ': 0}, HG), ('haloQ', {'halo': 0, 'haloQ': HG}, HG)]
        for comp, kw, g in comps:
            z = zero(f, **kw)
            if 'q' in f:
                z = {**z, **{k: kw.get(k, 0) for k in ('gainQ', 'haloQ')}}
            jobs.append({'out': f'{f["name"]}.{comp}.png', 'folds': [z]})
            names.append((f['name'], comp, g))
    shell_terms = [('rim', [SG, 0, rimp, 0], 0, SG), ('body', [0, SG, rimp, 0], 0, SG),
                   ('inner', [0, 0, rimp, SG], 0, SG), ('points', [0, 0, rimp, 0], PG, PG)]
    if '--no-shell-body' in a:  # the broad shell glow reads as haze over the whole orb
        shell_terms = [t for t in shell_terms if t[0] != 'body']
    if '--no-points' in a:  # random surface points read as speckle
        shell_terms = [t for t in shell_terms if t[0] != 'points']
    for comp, shell, pts, g in shell_terms:
        jobs.append({'out': f'shell.{comp}.png', 'folds': [], 'lookFull': look(power, shell, pts)})
        names.append(('shell', comp, g))
    render(jobs, work, '--no-build' not in a)

    plate = compose.C.load(plate_p).astype(float)
    ref = compose.C.load(compose.REF).astype(float)[compose.Y0:compose.Y0 + N, compose.X0:compose.X0 + N]
    rd = lambda o: compose.read_rgba(os.path.join(work, o.replace('.png', '.rgba')))
    lum = lambda rgb: rgb[..., 0] * 0.299 + rgb[..., 1] * 0.587 + rgb[..., 2] * 0.114
    st = rd('static.png')
    static = compose.composite(plate, st)
    cols = []
    for job, (_, _, g) in zip(jobs[1:], names):
        cols.append(lum(rd(job['out'])[..., :3] - st[..., :3]) / g)
    cx, cy, r = compose.SPEC['orb']
    yy, xx = np.mgrid[0:N, 0:N]
    disc = np.hypot(xx - (cx - compose.X0), yy - (cy - compose.Y0)) < r
    # optional Gaussian blur before the comparison: a traced line 1-2 px off the reference ridge
    # then costs little, so the fit sets each line's brightness instead of trading it for haze
    import ridge
    soft = (lambda im: ridge.blur(im, sigma)) if sigma > 0 else (lambda im: im)
    half = lambda im: soft(im).reshape(N // 2, 2, N // 2, 2).mean((1, 3))
    m = half(disc.astype(float)) > 0.99
    A = np.stack([half(c)[m] for c in cols], 1)
    b = half(lum(ref) - lum(static))[m]
    scale = np.sqrt((A * A).sum(0)) + 1e-9
    # unit-norm columns; the ridge (lam added to every eigenvalue of A'A) only tames collinear terms
    An = np.vstack([A / scale, np.sqrt(lam) * np.eye(A.shape[1])])
    bn = np.r_[b, np.zeros(A.shape[1])]
    c = nnls(An, bn)
    for _ in range(irls):  # L1 (the comparator's MAE) by iteratively reweighted least squares
        r = np.abs(An[:len(b)] @ c - b)
        w = 1 / np.sqrt(np.maximum(r, 2.0))
        c = nnls(np.vstack([An[:len(b)] * w[:, None], An[len(b):]]), np.r_[b * w, np.zeros(A.shape[1])])
    c = c / scale

    fit = {'folds': {}, 'cap': power, 'rim_power': rimp, 'absorb': absorb}
    for (name, comp, _), v in zip(names, c):
        if name == 'shell':
            fit.setdefault('shell_terms', {})[comp] = float(v)
        else:
            fit['folds'].setdefault(name, {})[comp] = float(v)
    s = fit['shell_terms']
    fit['shell'] = [s['rim'], s.get('body', 0.0), rimp, s['inner']]
    fit['points'] = s.get('points', 0.0)
    json.dump(fit, open(os.path.join(work, 'fit.json'), 'w'), indent=1)

    # Stipple is not fitted by least squares: dots whose phase differs from the reference always
    # raise a pixel error, so an error fit would remove a feature the reference clearly has.
    # Instead the stipple scale k is chosen so the orb's fine-detail energy matches the reference.
    base = {f['name']: f['dots'] for f in sheets}
    ks = [float(v) for v in arg(a, '--dots', '0.5,1,2,3').split(',')]
    jobs = []
    for k in ks:
        g = {n: {**v, 'dots': base[n] * k} for n, v in fit['folds'].items()}
        fs = [f for f in export.folds(g) if f['name'] in g]
        jobs.append({'out': f'fitted-k{k}.png', 'folds': fs, 'lookFull': look(power, fit['shell'], fit['points']), 'absorb': absorb})
    render(jobs, work, False)
    res = compose.main([plate_p] + [os.path.join(work, f'fitted-k{k}.rgba') for k in ks])
    kbest = min(ks, key=lambda k: abs(res[f'fitted-k{k}']['fine'] - 1.0))
    for n, v in fit['folds'].items():
        v['dots'] = base[n] * kbest
    fit['dots_scale'] = kbest
    json.dump(fit, open(os.path.join(work, 'fit.json'), 'w'), indent=1)
    print('stipple scale', kbest)
    print('shell', [round(v, 3) for v in fit['shell']], 'points', round(fit['points'], 3))
    top = sorted(fit['folds'].items(), key=lambda kv: -kv[1].get('gain', 0))[:8]
    print('brightest folds', [(k, round(v['gain'], 2)) for k, v in top])
    return res

if __name__ == '__main__':
    main(sys.argv[1:])
