"""Named fold lines of the Energy Core (stage px), assembled from the ridge polylines that
curves.py extracts from the reference (ids refer to reference_ridges.json) plus a few bridge
points across junctions. The polylines are Gaussian-smoothed along the arc (sigma 6 px).

    python3 design.py [<ridges.json>] [<out-dir>]   # writes named_curves.json/.png for review
"""
import json, os, sys, numpy as np
from PIL import Image, ImageDraw
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '../../..'))
EX = None

def load(path=os.path.join(HERE, 'reference_ridges.json')):
    global EX
    EX = json.load(open(path))
    return EX

def seg(i, a=0, b=None, rev=False):
    p = np.array(EX[i]['pts'], float)[a:b]
    return p[::-1] if rev else p

def pts(*xy):
    return np.array(xy, float).reshape(-1, 2)

def gauss_smooth(p, sigma=6.0):
    """Gaussian smoothing along the arc (1 px samples) with odd reflection at the ends, so the
    endpoints and end directions are kept."""
    p = np.asarray(p, float)
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(p, axis=0).T))]
    n = max(2, int(round(s[-1])) + 1)
    t = np.linspace(0, s[-1], n)
    q = np.c_[np.interp(t, s, p[:, 0]), np.interp(t, s, p[:, 1])]
    r = int(3 * sigma)
    if n < 4 or r < 1:
        return q
    k = np.exp(-np.arange(-r, r + 1) ** 2 / (2 * sigma * sigma)); k /= k.sum()
    out = q.copy()
    for d in range(2):
        a = q[:, d]
        pad = np.r_[2 * a[0] - a[r:0:-1], a, 2 * a[-1] - a[-2:-r - 2:-1]]
        out[:, d] = np.convolve(pad, k, 'valid')
    return out

def smooth_resample(p, step=3.0, win=7):
    p = gauss_smooth(p)
    # moving-average smoothing (keeps endpoints), then uniform arc-length resampling
    p = np.asarray(p, float)
    # drop duplicates
    keep = np.r_[True, np.hypot(*np.diff(p, axis=0).T) > 1e-6]
    p = p[keep]
    if len(p) > win:
        k = np.ones(win) / win
        q = p.copy()
        for d in range(2):
            pad = np.r_[np.full(win // 2, p[0, d]), p[:, d], np.full(win // 2, p[-1, d])]
            q[:, d] = np.convolve(pad, k, 'valid')
        q[0], q[-1] = p[0], p[-1]
        p = q
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(p, axis=0).T))]
    n = max(2, int(round(s[-1] / step)) + 1)
    t = np.linspace(0, s[-1], n)
    return np.c_[np.interp(t, s, p[:, 0]), np.interp(t, s, p[:, 1])]

def chain(*parts):
    return np.vstack([np.asarray(x, float) for x in parts])

# shell rim ring of the reference: circle through its brightness peak at 136 angles (bottom excluded,
# outliers rejected), stage px; its outer half-maximum edge lies at 217.9 px (stageCamera SHELL_*)
RIM_C, RIM_R = (815.5, 381.4), 216.1

def rim_arc(a0, a1, r=207.0, n=48):
    """Arc of a circle concentric with the shell from angle a0 to a1 (degrees, screen
    coordinates: 0 = right, 90 = down)."""
    a = np.radians(np.linspace(a0, a1, n))
    return np.c_[RIM_C[0] + r * np.cos(a), RIM_C[1] + r * np.sin(a)]

def angle(xy):
    return float(np.degrees(np.arctan2(xy[1] - RIM_C[1], xy[0] - RIM_C[0])))

def cut(p, start=None, end=None):
    """Sub-polyline of p from the vertex nearest `start` to the vertex nearest `end`."""
    p = np.asarray(p, float)
    i = 0 if start is None else int(np.argmin(np.hypot(*(p - start).T)))
    j = len(p) - 1 if end is None else int(np.argmin(np.hypot(*(p - end).T)))
    return p[i:j + 1] if i <= j else p[j:i + 1][::-1]

def curves_def():
    return {
        # main S fold: left rim -> lobe bottom -> centre -> flattens to (914,316) -> right lobe arc
        'S': chain(seg(2, rev=True), pts(925, 320), seg(16, rev=True)),
        # upper edge of the bright central band
        'Bup': chain(seg(11), pts(800, 362, 822, 349), seg(5, rev=True)),
        'B15': seg(15),
        'Twist': chain(seg(21, rev=True), pts(968, 266, 985, 280)),
        'D4': seg(4, rev=True),
        'R6': seg(6, rev=True),
        'Top': seg(3, rev=True),
        'UL8': seg(8),
        'UL18': seg(18, rev=True),
        'F9': seg(9),
        'F7': chain(seg(7, rev=True), pts(840, 465, 870, 459, 893, 448)),
        'CuspLo': chain(seg(23), seg(13, rev=True)),
        'Eye': seg(22, rev=True),
        'V10': seg(10, rev=True),
        'Bot': chain(seg(12), pts(830, 597, 880, 593, 930, 578, 975, 552, 1005, 520, 1025, 475)),
        'FL14': seg(14, rev=True),
        'FL27': seg(27, rev=True),
        'L17': seg(17, rev=True),
        'L26': seg(26),
        'L24': seg(24, rev=True),
        # faint upper edge of the left lobe: the band's upper edge continued to the left rim
        'BupExt': chain(pts(604, 357, 615, 368, 630, 380, 655, 394, 680, 400), seg(11), pts(800, 362, 822, 349), seg(5, rev=True)),
        # swallowtail cusp, upper branch (ridge maxima up to y 405, then towards the S arc)
        'CuspUp': pts(908, 442, 911, 435, 916, 425, 921, 415, 925, 405, 930, 392, 936, 378, 942, 364, 948, 350, 952, 341),
        # outer edge of the bowl: focal point along the bottom rim to the right
        'BowlOut': seg(1, rev=True),
    }

def build(ridges=None):
    global CURVES
    if EX is None or ridges:
        load(ridges) if ridges else load()
    CURVES = curves_def()
    return {k: smooth_resample(v) for k, v in CURVES.items()}

def draw(curves, out, base=os.path.join(ROOT, 'docs/design/reference/hud-dashboard-1600x900.jpg'), x0=596, y0=155, S=445, Z=2):
    im = Image.open(base).convert('RGB').crop((x0, y0, x0 + S, y0 + S)).resize((S * Z, S * Z), Image.LANCZOS)
    im = Image.blend(im, Image.new('RGB', im.size), 0.45)
    d = ImageDraw.Draw(im)
    cols = [(255,70,70),(70,255,70),(80,150,255),(255,230,50),(255,70,255),(50,255,255),(255,150,30),(190,130,255),(255,255,255)]
    for i, (k, p) in enumerate(curves.items()):
        q = [((x - x0) * Z, (y - y0) * Z) for x, y in p]
        c = cols[i % len(cols)]
        d.line(q, fill=c, width=2)
        m = q[len(q) // 2]
        d.text((m[0] + 3, m[1] - 12), k, fill=c)
    im.save(out)

if __name__ == '__main__':
    ridges = sys.argv[1] if len(sys.argv) > 1 else None
    out = sys.argv[2] if len(sys.argv) > 2 else '.'
    c = build(ridges)
    json.dump({k: [[round(x, 1), round(y, 1)] for x, y in v] for k, v in c.items()}, open(os.path.join(out, 'named_curves.json'), 'w'))
    draw(c, os.path.join(out, 'named_curves.png'))
    for k, v in c.items(): print(k, len(v), v[0].round(0), v[-1].round(0))
