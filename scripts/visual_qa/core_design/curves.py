"""Extract the fold lines (bright ridges) of the reference orb as polylines in stage px.

    python3 curves.py <image> <out.json> [<labels.png>]

Ridges: largest negative Hessian eigenvalue of the Gaussian-blurred luma (sigma 1.6 and 2.6 px),
non-maximum suppressed across the ridge, thresholded at the 86th percentile inside the orb disc,
linked into 8-connected polylines (>= 10 px). Deterministic: design.py refers to the ids in order.
"""
import numpy as np, sys, json
from PIL import Image, ImageDraw
sys.path.insert(0, __file__.rsplit('/',1)[0])
from ridge import blur

CX, CY, W = 816, 378, 240

def hess(L, s):
    b = blur(L, s)
    gy, gx = np.gradient(b); gyy, gyx = np.gradient(gy); gxy, gxx = np.gradient(gx)
    tr = gxx + gyy; det = gxx*gyy - gxy*gxy; disc = np.sqrt(np.maximum(tr*tr/4 - det, 0))
    l1 = tr/2 - disc
    # eigenvector of l1 (direction across the ridge)
    vx = gxy; vy = l1 - gxx
    alt = np.abs(vx) + np.abs(vy) < 1e-9
    vx = np.where(alt, 1.0, vx); vy = np.where(alt, 0.0, vy)
    n = np.hypot(vx, vy); vx /= n; vy /= n
    return np.maximum(-l1, 0) * s * s, vx, vy

def extract(path, thr_pct=86.0, min_len=10):
    L = np.asarray(Image.open(path).convert('L'), float)[CY-W:CY+W, CX-W:CX+W]
    r1, vx, vy = hess(L, 1.6)
    r2, vx2, vy2 = hess(L, 2.6)
    use2 = r2 > r1
    R = np.where(use2, r2, r1); vx = np.where(use2, vx2, vx); vy = np.where(use2, vy2, vy)
    H, Wd = R.shape
    yy, xx = np.mgrid[0:H, 0:Wd]
    # restrict to the orb disc
    inside = (xx - W)**2 + (yy - W)**2 < 222**2
    def sample(a, x, y):
        x = np.clip(x, 0, Wd-1.001); y = np.clip(y, 0, H-1.001)
        x0 = x.astype(int); y0 = y.astype(int); fx = x - x0; fy = y - y0
        return (a[y0, x0]*(1-fx)*(1-fy) + a[y0, x0+1]*fx*(1-fy) + a[y0+1, x0]*(1-fx)*fy + a[y0+1, x0+1]*fx*fy)
    a1 = sample(R, xx + vx, yy + vy); a2 = sample(R, xx - vx, yy - vy)
    nms = (R >= a1) & (R >= a2) & inside
    thr = np.percentile(R[inside], thr_pct)
    M = nms & (R > thr)
    # link: 8-connected components, then order each component into a path by greedy walk
    lab = -np.ones(M.shape, int)
    comps = []
    pts = set(zip(*np.nonzero(M)))
    nb = [(-1,-1),(-1,0),(-1,1),(0,-1),(0,1),(1,-1),(1,0),(1,1)]
    while pts:
        seed = pts.pop(); comp = [seed]; stack = [seed]
        while stack:
            y, x = stack.pop()
            for dy, dx in nb:
                q = (y+dy, x+dx)
                if q in pts:
                    pts.remove(q); comp.append(q); stack.append(q)
        if len(comp) >= min_len: comps.append(comp)
    curves = []
    for comp in comps:
        s = set(comp)
        deg = {p: sum((p[0]+dy, p[1]+dx) in s for dy, dx in nb) for p in comp}
        ends = [p for p in comp if deg[p] == 1] or [comp[0]]
        # walk from an end, always to the unvisited neighbour
        start = ends[0]; path = [start]; seen = {start}
        cur = start
        while True:
            nxt = [(cur[0]+dy, cur[1]+dx) for dy, dx in nb if (cur[0]+dy, cur[1]+dx) in s and (cur[0]+dy, cur[1]+dx) not in seen]
            if not nxt: break
            nxt.sort(key=lambda q: abs(q[0]-cur[0]) + abs(q[1]-cur[1]))
            cur = nxt[0]; path.append(cur); seen.add(cur)
        if len(path) >= min_len:
            strength = float(np.mean([R[p] for p in path]))
            curves.append({'pts': [[int(p[1]) + CX - W, int(p[0]) + CY - W] for p in path], 'strength': strength})
    curves.sort(key=lambda c: -len(c['pts']) * c['strength'])
    return curves, R

if __name__ == '__main__':
    src, out_json, out_png = sys.argv[1:4]
    curves, R = extract(src)
    json.dump(curves, open(out_json, 'w'))
    base = Image.open(src).convert('RGB').crop((CX-W, CY-W, CX+W, CY+W)).resize((960, 960))
    base = Image.blend(base, Image.new('RGB', base.size), 0.55)
    d = ImageDraw.Draw(base)
    cols = [(255,80,80),(80,255,80),(90,160,255),(255,220,60),(255,80,255),(60,255,255),(255,150,40),(180,120,255)]
    for i, c in enumerate(curves[:60]):
        pts = [((x-(CX-W))*2, (y-(CY-W))*2) for x, y in c['pts']]
        col = cols[i % len(cols)]
        d.line(pts, fill=col, width=2)
        mx, my = pts[len(pts)//2]
        d.text((mx+3, my-10), str(i), fill=col)
    base.save(out_png)
    print(len(curves), 'curves;', ' '.join(f"{i}:{len(c['pts'])}" for i, c in enumerate(curves[:60])))
