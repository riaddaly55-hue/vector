"""Measure the home screen against the official reference and the official Orb art (gates V-1, V-2, V-3).

    python -I scripts/visual_qa/compare_home.py <capture.png> <capture.json> <out-prefix> [--ref <image>|-]

<capture.json> is the JSON line canonical.cjs prints for the capture: the Orb renderer, its device frame and
the canvas size. --ref defaults to docs/design/reference/official/hud-idle-1671x941.webp; pass "-" for a
capture without a reference (other viewports, Arabic, the dashboard): V-2, V-3 and the background are then
measured against the art alone.

Needs the analysis environment of scripts/visual_qa/orb/README.md (opencv-python-headless 5.1.0,
numpy 2.5.5, scikit-image 0.26.0) plus scipy 1.18.1 and Pillow.

What is measured (thresholds: docs/capability-quality-gates.md):

V-1  capture against the reference, with the regions of regions/home-idle.json (reference px):
     * Orb: NCC of the R-B "orangeness" maps over the union of both Orbs (the Phase A definition, so the
       values compare with docs/orb-identity-and-motion-spec.md section 2), SSIM, mean Lab colour ΔE2000;
       position and size from the same ECC registration of the art onto each image.
     * Clock and date: ink boxes (luma >= 64, low saturation) per side in px; ink colour ΔE2000.
     * Accent bracket: horizontal line centre and FWHM thickness (medians over columns) and its right end;
       diagonal line position and slope from fitted centres per row.
     * Background (outside the Orb box and the clock widget): share of pixels exactly 0, maximum.
     * Whole frame: MAE, PSNR, SSIM, edge F1 (compare.py's definitions), reported but not thresholded.
V-2  capture against the art. The WebGL renderer is emulated on the CPU (the same tent filter, device frame
     and 8-bit intermediate textures), so the expected image E is exact up to rounding. Inside the Orb:
     NCC, mean Lab ΔE, and the mirrored control (E of the mirrored art at the same anchor), which must
     score < 0.5. Independently of the frame the page declares, the art is registered onto the capture
     (ECC, affine): scale x/y, rotation, shear and anchor position are compared with the declared frame.
     On other views the Orb region is also limited to the Orb's box (the art's support, mapped by the
     declared frame, plus the mask's 2 px dilation): since Phase C Day 1.1 the interface is gold, so orange
     pixels elsewhere on the dashboard are interface, not Orb. The box holds every pixel the renderer can
     draw; on the home screen nothing changes.
V-3  nothing beneath the Orb: every pixel below the Orb's bounding box <= 19. The box is the art's own
     support at that threshold (every art pixel brighter than 19, mapped by the declared frame and widened
     by the filter's 1 px reach), so below it the art itself contributes nothing above 19. Also the non-art
     residual |capture - E| outside the clock widget (home) or over the Orb's box and the band below it
     (other views): anything drawn that is not the art (a pedestal, floor, reflection, tint or vignette)
     shows there. Boxes of HUD panels and text (canonical.cjs --boxes), widened by --box-margin for their
     glows, are excluded on other views.

Writes <prefix>-report.json, -side.png (reference | capture), -diff.png (|reference - capture| x 4),
-ssim.png, -orb.png (reference | capture | E | |capture - E| x 32) and -clock.png (reference, capture and
difference x 4, magnified 4x).
"""
import argparse
import hashlib
import json
import os
import sys

import cv2
import numpy as np
from PIL import Image
from scipy import sparse
from skimage.color import deltaE_ciede2000, rgb2lab
from skimage.metrics import structural_similarity

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
OFFICIAL = os.path.join(ROOT, "docs", "design", "reference", "official")
sys.path.insert(0, HERE)
import compare  # noqa: E402  (whole-frame MAE / SSIM / edge F1, as in the dashboard reports)

# frontend/src/orb/art.ts and renderer.ts
ANCHOR = (645.5, 564.24)  # art px, edge convention
CONTENT = (28, 44, 1240, 1096)  # x0, y0, x1, y1: the art is exactly 0 outside
MAX_TAPS = 64
MIN_SCALE = 2 / (MAX_TAPS - 2)
BG_MAX = 19  # the reference's maximum below the Orb (spec I-3)


def sha256(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def load_rgb(path):
    return np.asarray(Image.open(path).convert("RGB")).astype(np.float64)


def orange(img):
    """R - B, clipped: the Phase A "orangeness" map."""
    return np.clip(img[..., 0] - img[..., 2], 0, 255)


def luma(img):
    return img @ np.array([0.299, 0.587, 0.114])


# ---- the renderer, emulated ---------------------------------------------------------------------------


def tent(n_out, region0, origin, scale, n_in):
    """Weights of one filter pass, as in the FILTER shader: output index i (device px region0 + i) samples
    art index u = (device + 0.5 - origin) / scale - 0.5 with taps j where |j - u| < r, r = max(1, 1/scale).
    Every tap counts in the normalisation; taps outside 0..n_in-1 add no colour."""
    r = max(1.0, 1.0 / max(scale, MIN_SCALE))
    u = (region0 + np.arange(n_out) + 0.5 - origin) / scale - 0.5
    j0 = np.ceil(u - r)
    rows, cols, vals, wsum = [], [], [], np.zeros(n_out)
    for k in range(int(np.ceil(2 * r)) + 2):
        j = j0 + k
        w = 1 - np.abs(j - u) / r
        ok = w > 0
        wsum += np.where(ok, w, 0)
        inside = ok & (j >= 0) & (j < n_in)
        rows.append(np.nonzero(inside)[0])
        cols.append(j[inside].astype(int))
        vals.append(w[inside])
    rows, cols, vals = np.concatenate(rows), np.concatenate(cols), np.concatenate(vals)
    return sparse.csr_matrix((vals / wsum[rows], (rows, cols)), shape=(n_out, n_in))


def emulate(art, frame, canvas_wh):
    """The canvas the WebGL renderer draws for `frame` = (originX, originY, scaleX, scaleY), device px:
    pass 1 (rows) and pass 2 (columns) into 8-bit textures, composited 1:1 over black."""
    ox, oy, sx, sy = frame
    cw, ch = canvas_wh
    out = np.zeros((ch, cw, 3))
    x0 = max(0, int(np.floor(ox + CONTENT[0] * sx)) - 2)
    x1 = min(cw, int(np.ceil(ox + CONTENT[2] * sx)) + 2)
    y0 = max(0, int(np.floor(oy + CONTENT[1] * sy)) - 2)
    y1 = min(ch, int(np.ceil(oy + CONTENT[3] * sy)) + 2)
    if x1 <= x0 or y1 <= y0:
        return out
    wx = tent(x1 - x0, x0, ox, sx, art.shape[1])
    wy = tent(y1 - y0, y0, oy, sy, art.shape[0])
    q8 = lambda v: np.floor(v + 0.5)  # noqa: E731  float -> unorm8, round to nearest
    for c in range(3):
        t1 = q8((wx @ art[..., c].T).T)  # art rows x device columns
        out[y0:y1, x0:x1, c] = q8(wy @ t1)
    return out


# ---- measurements -------------------------------------------------------------------------------------


def ncc(a, b):
    x, y = a - a.mean(), b - b.mean()
    d = np.sqrt((x * x).sum() * (y * y).sum())
    return float((x * y).sum() / d) if d > 0 else 0.0


def orb_mask(*imgs, th=40):
    """Phase A mask: pixels where either image is orange (R - B > 40), dilated 5x5."""
    m = np.zeros(imgs[0].shape[:2], bool)
    for im in imgs:
        m |= orange(im) > th
    return cv2.dilate(m.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0


def lab(img):
    return rgb2lab(np.clip(img, 0, 255) / 255.0)


def mean_lab_de(a, b, m):
    la, lb = lab(a)[m].mean(axis=0), lab(b)[m].mean(axis=0)
    return float(deltaE_ciede2000(la[None], lb[None])[0]), la.round(2).tolist(), lb.round(2).tolist()


def extent(o, th=60):
    """Phase A bounding box: 0.2 % and 99.8 % quantiles of the pixels with orangeness > th."""
    ys, xs = np.nonzero(o > th)
    x0, x1 = np.quantile(xs, [0.002, 0.998])
    y0, y1 = np.quantile(ys, [0.002, 0.998])
    return [float(x0), float(y0), float(x1), float(y1)]


def register(art, img, exclude=None):
    """ECC affine registration of the art onto `img` on blurred orangeness maps (as hud_geom.py). Returns the
    art->image affine in pixel-centre coordinates and its correlation."""
    a, f = orange(art).astype(np.float32), orange(img).astype(np.float32)
    if exclude is not None:
        x0, y0, x1, y1 = exclude
        f[y0:y1, x0:x1] = 0
    ax0, ay0, ax1, ay1 = extent(a)
    fx0, fy0, fx1, fy1 = extent(f)
    s = ((fx1 - fx0) / (ax1 - ax0) + (fy1 - fy0) / (ay1 - ay0)) / 2
    w0 = np.array([[s, 0, (fx0 + fx1) / 2 - s * (ax0 + ax1) / 2], [0, s, (fy0 + fy1) / 2 - s * (ay0 + ay1) / 2]], np.float32)
    crit = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 500, 1e-7)
    ab, fb = cv2.GaussianBlur(a, (0, 0), 2), cv2.GaussianBlur(f, (0, 0), 2)
    cc, wi = cv2.findTransformECC(fb, ab, cv2.invertAffineTransform(w0).astype(np.float32), cv2.MOTION_AFFINE, crit, None, 5)
    return cv2.invertAffineTransform(wi).astype(np.float64), float(cc)


def describe(w):
    """Scale x/y, rotation and shear of an affine, and where the art's anchor lands (edge convention)."""
    sx, sy = np.hypot(w[0, 0], w[1, 0]), np.hypot(w[0, 1], w[1, 1])
    rot = np.degrees(np.arctan2(w[1, 0], w[0, 0]))
    shear = np.degrees(np.arctan2(w[0, 1], w[1, 1])) + rot  # 0 for a similarity
    ax, ay = ANCHOR[0] - 0.5, ANCHOR[1] - 0.5  # edge -> centre convention
    px, py = w @ np.array([ax, ay, 1.0])
    return {"scale_x": round(float(sx), 6), "scale_y": round(float(sy), 6), "rotation_deg": round(float(rot), 4),
            "shear_deg": round(float(shear), 4), "anchor": [round(float(px) + 0.5, 3), round(float(py) + 0.5, 3)]}


def ink_box(img, box, th=64, max_sat=0.45):
    x0, y0, x1, y1 = box
    crop = img[y0:y1, x0:x1]
    mx, mn = crop.max(axis=2), crop.min(axis=2)
    sat = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1), 0)
    ink = (luma(crop) >= th) & (sat <= max_sat)
    if not ink.any():
        return None, None
    ys, xs = np.nonzero(ink)
    core = ink & (luma(crop) >= 0.75 * luma(crop)[ink].max())
    return [int(xs.min()) + x0, int(ys.min()) + y0, int(xs.max()) + 1 + x0, int(ys.max()) + 1 + y0], crop[core]


def peak(profile):
    """Sub-pixel peak (parabolic) and FWHM (linear interpolation) of a 1-D profile; None if flat."""
    i = int(np.argmax(profile))
    m = profile[i]
    if m <= 0:
        return None, None
    c = float(i)
    if 0 < i < len(profile) - 1:
        a, b, d = profile[i - 1], profile[i], profile[i + 1]
        den = a - 2 * b + d
        c = i + (0.5 * (a - d) / den if den != 0 else 0.0)
    half = m / 2
    lft = i
    while lft > 0 and profile[lft - 1] > half:
        lft -= 1
    rgt = i
    while rgt < len(profile) - 1 and profile[rgt + 1] > half:
        rgt += 1
    if lft == 0 or rgt == len(profile) - 1:
        return c, None
    xl = lft - 1 + (half - profile[lft - 1]) / (profile[lft] - profile[lft - 1])
    xr = rgt + (profile[rgt] - half) / (profile[rgt] - profile[rgt + 1])
    return c, float(xr - xl)


def bracket(img, spec):
    """Accent line geometry: the horizontal segment's centre, thickness and right end; the diagonal's
    position and slope. Profiles are taken on the red channel (the line is orange)."""
    r = img[..., 0]
    hy0, hy1 = spec["horizontal"]["y"]
    hx0, hx1 = spec["horizontal"]["x"]
    centres, widths = [], []
    for x in range(hx0, hx1):
        c, w = peak(r[hy0:hy1, x])
        if c is not None:
            centres.append(hy0 + c + 0.5)  # pixel centre -> edge convention
        if w is not None:
            widths.append(w)
    cy = float(np.median(centres))
    row = r[int(cy - 3):int(cy + 4)].max(axis=0)
    plateau = float(np.median(row[hx0:hx1]))
    end = hx1
    while end < len(row) - 1 and row[end + 1] > plateau / 2:
        end += 1
    end = end + (row[end] - plateau / 2) / max(row[end] - row[end + 1], 1e-9) + 0.5
    dy0, dy1 = spec["diagonal"]["y"]
    dx0, dx1 = spec["diagonal"]["x"]
    ys, xs, dw = [], [], []
    for y in range(dy0, dy1):
        c, w = peak(r[y, dx0:dx1])
        if c is not None:
            ys.append(y + 0.5)
            xs.append(dx0 + c + 0.5)
        if w is not None:
            dw.append(w)
    slope, intercept = np.polyfit(ys, xs, 1)
    ymid = spec["diagonal"]["at_y"]
    return {
        "horizontal_centre_y": round(cy, 3),
        "horizontal_fwhm": round(float(np.median(widths)), 3),
        "horizontal_end_x": round(float(end), 2),
        "horizontal_peak_red": round(plateau, 1),
        "diagonal_x_at_y": round(float(intercept + slope * ymid), 3),
        "diagonal_slope_dx_dy": round(float(slope), 4),
        "diagonal_fwhm_perpendicular": round(float(np.median(dw)) / float(np.hypot(1, slope)), 3),
    }


def support_box(art, frame, w, h, th=BG_MAX):
    """Device-px box (x0, y0, x1, y1; end-exclusive) of every art pixel brighter than `th`, mapped by the
    declared frame and widened by the tent filter's reach (at most 1 device px when minifying)."""
    ys, xs = np.nonzero(art.max(axis=2) > th)
    ox, oy, sx, sy = frame
    x0 = int(np.floor(ox + sx * xs.min())) - 1
    y0 = int(np.floor(oy + sy * ys.min())) - 1
    x1 = int(np.ceil(ox + sx * (xs.max() + 1))) + 1
    y1 = int(np.ceil(oy + sy * (ys.max() + 1))) + 1
    return max(0, x0), max(0, y0), min(w, x1), min(h, y1)


def check(name, value, limit, ok):
    return {"name": name, "value": value, "limit": limit, "pass": bool(ok)}


def heat(d):
    return Image.fromarray(np.clip(d, 0, 255).astype(np.uint8)).convert("L")


def capture_box(box, meta, rtl=False):
    """A box given in reference px (1671x941) -> device px of this capture, through the app's stage fit
    (frontend/src/components/shell/stage.ts: uniform scale, centred) and the capture's devicePixelRatio. With
    rtl, the box is mirrored about the stage's centre line, as the Arabic layout mirrors the HUD."""
    def fit(vw, vh):
        s = min(vw / 1600, vh / 900)
        return s, vw / 2 - 800 * s, vh / 2 - 450 * s
    ks, kx, ky = fit(1671, 941)
    x0, y0, x1, y1 = [(box[0] - kx) / ks, (box[1] - ky) / ks, (box[2] - kx) / ks, (box[3] - ky) / ks]
    if rtl:
        x0, x1 = 1600 - x1, 1600 - x0
    vw, vh = (int(v) for v in meta.get("size", "1671x941").split("x"))
    s, left, top = fit(vw, vh)
    d = float(meta.get("dpr", 1))
    return [max(0, int(np.floor((left + x0 * s) * d))), max(0, int(np.floor((top + y0 * s) * d))),
            int(np.ceil((left + x1 * s) * d)), int(np.ceil((top + y1 * s) * d))]


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("capture")
    ap.add_argument("meta")
    ap.add_argument("prefix")
    ap.add_argument("--ref", default=os.path.join(OFFICIAL, "hud-idle-1671x941.webp"))
    ap.add_argument("--art", default=os.path.join(OFFICIAL, "orb-identity-1330x1183.webp"))
    ap.add_argument("--regions", default=os.path.join(HERE, "regions", "home-idle.json"))
    ap.add_argument("--boxes", help="layout boxes from canonical.cjs --boxes: HUD panels and text, excluded from V-3")
    ap.add_argument("--box-margin", type=float, default=18.0,
                    help="CSS px added around each HUD box for the glow drawn outside it: the largest outer "
                         "box-shadow blur among the dashboard's elements (panels 18 px, command bar 16 px)")
    a = ap.parse_args()

    meta = json.loads(open(a.meta).read().strip().splitlines()[-1])
    spec = json.load(open(a.regions))
    shot = load_rgb(a.capture)
    art = load_rgb(a.art)
    h, w = shot.shape[:2]
    orb = meta["orb"]
    frame = orb["frame"]
    widget = capture_box(spec["clock_widget"], meta, rtl=meta.get("lang", "en") != "en")
    home = meta.get("view", "home") == "home"
    off_widget = np.ones((h, w), bool)
    if home:
        off_widget[widget[1]:widget[3], widget[0]:widget[2]] = False
    hud = np.zeros((h, w), bool)  # HUD panels and text of other views, with their decoration
    if a.boxes:
        d = float(meta.get("dpr", 1))
        mg = a.box_margin
        for entries in json.load(open(a.boxes))["boxes"].values():
            for e in entries:
                x0, y0, x1, y1 = e["box"]  # CSS px
                hud[max(0, int(np.floor((y0 - mg) * d))):int(np.ceil((y1 + mg) * d)),
                    max(0, int(np.floor((x0 - mg) * d))):int(np.ceil((x1 + mg) * d))] = True
    off_widget &= ~hud
    report = {
        "inputs": {"capture": os.path.basename(a.capture), "capture_sha256": sha256(a.capture), "art_sha256": sha256(a.art),
                   "size": [w, h], "renderer": orb["renderer"], "frame": frame, "view": orb.get("view"), "lang": meta.get("lang"),
                   "gl_renderer": orb.get("glRenderer"), "roboto_loaded": orb.get("roboto")},
    }

    # ---- V-2: identity against the art --------------------------------------------------------------
    exp = emulate(art, frame, (w, h))
    ox, oy, sx, sy = frame
    mirrored = emulate(art[:, ::-1], (ox + sx * (2 * ANCHOR[0] - art.shape[1]), oy, sx, sy), (w, h))
    v2_region = off_widget.copy()  # the Orb region of V-2: on other views, only the Orb's box (see the docstring)
    if not home:
        bx0, by0, bx1, by1 = support_box(art, frame, w, h, th=0)
        orb_box = np.zeros((h, w), bool)
        orb_box[max(0, by0 - 2):by1 + 2, max(0, bx0 - 2):bx1 + 2] = True
        v2_region &= orb_box
    m = orb_mask(shot, exp) & v2_region
    o_cap, o_exp = orange(shot), orange(exp)
    structure = (o_exp > 40) & off_widget
    de_mean, lab_cap, lab_exp = mean_lab_de(shot, exp, structure)
    de_px = deltaE_ciede2000(lab(shot)[structure], lab(exp)[structure])
    resid = np.abs(shot - exp).max(axis=2)
    reg, cc = register(art, shot, exclude=widget)
    geo = describe(reg)
    declared = {"scale": round(sx, 6), "anchor": [round(ox + sx * ANCHOR[0], 3), round(oy + sy * ANCHOR[1], 3)]}
    v2 = {
        "ncc_orangeness": round(ncc(o_cap[m], o_exp[m]), 5),
        "ncc_rgb": round(ncc(shot[m], exp[m]), 5),
        "mirrored_control_ncc": round(ncc(o_cap[m | orb_mask(mirrored)], orange(mirrored)[m | orb_mask(mirrored)]), 4),
        "mean_lab_capture": lab_cap, "mean_lab_art": lab_exp,
        "mean_lab_delta_e2000": round(de_mean, 4),
        "per_pixel_delta_e2000": {"mean": round(float(de_px.mean()), 4), "p99": round(float(np.quantile(de_px, 0.99)), 4)},
        "abs_diff_vs_emulation": {"max": int(resid[v2_region].max()), "share_0": round(float((resid[v2_region] == 0).mean()), 6),
                                  "share_le_1": round(float((resid[v2_region] <= 1).mean()), 6), "share_le_2": round(float((resid[v2_region] <= 2).mean()), 6)},
        "registration": {"ecc": round(cc, 5), **geo},
        "declared": declared,
    }
    v2["registration"]["anchor_error_px"] = round(float(np.hypot(geo["anchor"][0] - declared["anchor"][0], geo["anchor"][1] - declared["anchor"][1])), 3)
    v2["registration"]["scale_error_pct"] = round(100 * ((geo["scale_x"] + geo["scale_y"]) / 2 / sx - 1), 3)
    v2["checks"] = [
        check("NCC against the art (orangeness, Orb region)", v2["ncc_orangeness"], ">= 0.99", v2["ncc_orangeness"] >= 0.99),
        check("mean Lab ΔE2000 against the art", v2["mean_lab_delta_e2000"], "<= 2", de_mean <= 2),
        check("mirrored control NCC", v2["mirrored_control_ncc"], "< 0.5", v2["mirrored_control_ncc"] < 0.5),
        check("no rotation (registered)", geo["rotation_deg"], "|x| <= 0.05 deg", abs(geo["rotation_deg"]) <= 0.05),
        check("uniform scale (registered x/y)", round(geo["scale_x"] / geo["scale_y"], 5), "1 ± 0.002", abs(geo["scale_x"] / geo["scale_y"] - 1) <= 0.002),
    ]
    v2["pass"] = all(c["pass"] for c in v2["checks"])
    report["V-2"] = v2

    # ---- V-3: nothing beneath the Orb ---------------------------------------------------------------
    sup = support_box(art, frame, w, h)
    below = np.zeros((h, w), bool)
    if home:
        below[sup[3]:, :] = True  # full width: on the home screen there is nothing else below the Orb
    else:
        below[sup[3]:, sup[0]:sup[2]] = True
    below &= ~hud
    if home:
        region = off_widget
    else:
        region = np.zeros((h, w), bool)
        region[sup[1]:sup[3], sup[0]:sup[2]] = True
        region = (region | below) & ~hud
    bvals = shot[below].max(axis=1) if below.any() else np.zeros(1)
    v3 = {
        "orb_box": list(sup),
        "below_pixels": int(below.sum()),
        "below_max": int(bvals.max()),
        "below_max_in_art": int(exp[below].max()) if below.any() else 0,
        "below_share_exact_0": round(float((bvals == 0).mean()), 5),
        "non_art_region_pixels": int(region.sum()),
        "non_art_residual_max": int(resid[region].max()),
        "non_art_residual_pixels_over_2": int((resid[region] > 2).sum()),
    }
    v3["checks"] = [
        check("max below the Orb's bounding box", v3["below_max"], f"<= {BG_MAX}", v3["below_max"] <= BG_MAX),
        check("non-art residual |capture - art|" + (" outside the clock widget" if home else " over and below the Orb, outside HUD boxes"),
              v3["non_art_residual_max"], "<= 2 (WebGL) / reported (img)", orb["renderer"] == "img" or v3["non_art_residual_max"] <= 2),
    ]
    v3["pass"] = all(c["pass"] for c in v3["checks"])
    report["V-3"] = v3

    # ---- background (home): everything outside the Orb's box and the clock widget ---------------------
    bg = off_widget.copy()
    bg[sup[1]:sup[3], sup[0]:sup[2]] = False
    vals = shot[bg].max(axis=1)
    report["background"] = {"region": "home: outside the Orb's box and the clock widget" if home else "outside the Orb's box and HUD boxes (not a gate on this view)",
                            "pixels": int(bg.sum()), "share_exact_0": round(float((vals == 0).mean()), 5), "max": int(vals.max()),
                            "histogram_0_1_2_3_4plus": [int((vals == k).sum()) for k in range(4)] + [int((vals >= 4).sum())],
                            "whole_frame_share_exact_0": round(float((shot.max(axis=2) == 0).mean()), 5)}
    if home and a.ref == "-":  # other viewports and Arabic: the background gate without the reference
        bgc = [check("background share exactly 0", report["background"]["share_exact_0"], ">= 0.95", report["background"]["share_exact_0"] >= 0.95),
               check("background maximum", report["background"]["max"], f"<= {BG_MAX}", report["background"]["max"] <= BG_MAX)]
        report["background"]["checks"] = bgc
        report["background"]["pass"] = all(c["pass"] for c in bgc)

    if a.ref != "-":
        ref = load_rgb(a.ref)
        if ref.shape != shot.shape:
            sys.exit(f"reference is {ref.shape[1]}x{ref.shape[0]}, capture {w}x{h}: capture at the reference size")
        v1 = {}
        # Orb, Phase A definition
        excl = spec["phase_a_exclude"]
        keep = np.ones((h, w), bool)
        keep[excl[1]:excl[3], excl[0]:excl[2]] = False
        mo = orb_mask(ref, shot) & keep
        o_ref = orange(ref)
        de_ref, lab_ref, lab_shot = mean_lab_de(ref, shot, (o_ref > 40) & keep)
        reg_ref, cc_ref = register(art, ref, exclude=excl)
        g_ref = describe(reg_ref)
        b = [int(v) for v in spec["orb_bbox"]]
        g = lambda im: luma(im)[b[1]:b[3], b[0]:b[2]]  # noqa: E731
        v1["orb"] = {
            "ncc_orangeness": round(ncc(o_ref[mo], o_cap[mo]), 5),
            "ncc_orangeness_art_ceiling": round(ncc(o_ref[mo], o_exp[mo]), 5),
            "ssim_luma_bbox": round(float(structural_similarity(g(ref), g(shot), data_range=255, gaussian_weights=True, sigma=1.5, use_sample_covariance=False)), 5),
            "mean_lab_reference": lab_ref, "mean_lab_capture": lab_shot, "mean_lab_delta_e2000": round(de_ref, 3),
            "bbox_reference": [round(v, 1) for v in extent(o_ref * keep)], "bbox_capture": [round(v, 1) for v in extent(o_cap * keep)],
            "registration_reference": {"ecc": round(cc_ref, 5), **g_ref},
            "registration_capture": {"ecc": round(cc, 5), **geo},
        }
        dpos = float(np.hypot(geo["anchor"][0] - g_ref["anchor"][0], geo["anchor"][1] - g_ref["anchor"][1]))
        dscale = 100 * (((geo["scale_x"] + geo["scale_y"]) / 2) / ((g_ref["scale_x"] + g_ref["scale_y"]) / 2) - 1)
        v1["orb"]["anchor_offset_px"] = [round(geo["anchor"][0] - g_ref["anchor"][0], 3), round(geo["anchor"][1] - g_ref["anchor"][1], 3)]
        v1["orb"]["scale_offset_pct"] = round(dscale, 3)
        # text
        text = {}
        for k, box in spec["text"].items():
            rb, rc = ink_box(ref, box)
            cb, ccore = ink_box(shot, box)
            de = float(deltaE_ciede2000(lab(rc.mean(axis=0)[None, None])[0], lab(ccore.mean(axis=0)[None, None])[0])[0])
            text[k] = {"ink_box_reference": rb, "ink_box_capture": cb, "side_errors_px": [c - r for c, r in zip(cb, rb, strict=True)],
                       "ink_rgb_reference": rc.mean(axis=0).round(1).tolist(), "ink_rgb_capture": ccore.mean(axis=0).round(1).tolist(),
                       "ink_delta_e2000": round(de, 3)}
        v1["text"] = text
        br, bc = bracket(ref, spec["bracket"]), bracket(shot, spec["bracket"])
        v1["bracket"] = {"reference": br, "capture": bc, "difference": {k: round(bc[k] - br[k], 3) for k in br}}
        # background on the reference, same mask
        rvals = ref[bg].max(axis=1)
        report["background"]["reference"] = {"share_exact_0": round(float((rvals == 0).mean()), 5), "max": int(rvals.max()),
                                              "whole_frame_share_exact_0": round(float((ref.max(axis=2) == 0).mean()), 5)}
        # whole frame
        p = compare.Pair(ref.astype(np.float32), shot.astype(np.float32))
        whole = p.metrics(np.ones((h, w), bool))
        mse = float(((ref - shot) ** 2).mean())
        whole["psnr_db"] = round(10 * np.log10(255 ** 2 / mse), 3) if mse > 0 else None
        whole["ssim_rgb"] = round(float(structural_similarity(ref, shot, data_range=255, channel_axis=2, gaussian_weights=True, sigma=1.5, use_sample_covariance=False)), 5)
        whole["share_pixels_diff_gt_8"] = round(float((np.abs(ref - shot).max(axis=2) > 8).mean()), 5)
        v1["whole_frame"] = whole
        ink_err = max(abs(e) for t in text.values() for e in t["side_errors_px"])
        v1["checks"] = [
            check("Orb NCC against the reference (orangeness)", v1["orb"]["ncc_orangeness"], ">= 0.88", v1["orb"]["ncc_orangeness"] >= 0.88),
            check("Orb anchor position against the reference registration", round(dpos, 3), "<= 1 px", dpos <= 1),
            check("Orb scale against the reference registration", v1["orb"]["scale_offset_pct"], "|x| <= 0.5 %", abs(dscale) <= 0.5),
            check("clock and date ink boxes", ink_err, "<= 1 px per side", ink_err <= 1),
            check("text colour ΔE2000", max(t["ink_delta_e2000"] for t in text.values()), "<= 3", all(t["ink_delta_e2000"] <= 3 for t in text.values())),
            check("accent line position (horizontal centre, diagonal)",
                  [v1["bracket"]["difference"]["horizontal_centre_y"], v1["bracket"]["difference"]["diagonal_x_at_y"]],
                  "<= 1 px", abs(v1["bracket"]["difference"]["horizontal_centre_y"]) <= 1 and abs(v1["bracket"]["difference"]["diagonal_x_at_y"]) <= 1),
            check("accent line thickness (horizontal, diagonal)",
                  [v1["bracket"]["difference"]["horizontal_fwhm"], v1["bracket"]["difference"]["diagonal_fwhm_perpendicular"]],
                  "<= 0.5 px", abs(v1["bracket"]["difference"]["horizontal_fwhm"]) <= 0.5 and abs(v1["bracket"]["difference"]["diagonal_fwhm_perpendicular"]) <= 0.5),
            check("background share exactly 0", report["background"]["share_exact_0"], ">= 0.95", report["background"]["share_exact_0"] >= 0.95),
            check("background maximum", report["background"]["max"], f"<= {BG_MAX}", report["background"]["max"] <= BG_MAX),
        ]
        v1["pass"] = all(c["pass"] for c in v1["checks"])
        report["V-1"] = v1

        # images
        Image.fromarray(np.concatenate([ref, shot], 1).astype(np.uint8)).save(f"{a.prefix}-side.png")
        heat(np.abs(ref - shot).max(axis=2) * 4).save(f"{a.prefix}-diff.png")
        Image.fromarray((np.clip(p.ssim, 0, 1) * 255).astype(np.uint8)).save(f"{a.prefix}-ssim.png")
        wx0, wy0, wx1, wy1 = spec["clock_widget"]
        rows = [ref[wy0:wy1, wx0:wx1], shot[wy0:wy1, wx0:wx1], np.repeat(np.clip(np.abs(ref - shot)[wy0:wy1, wx0:wx1].max(axis=2, keepdims=True) * 4, 0, 255), 3, 2)]
        clock = np.concatenate(rows, 0).astype(np.uint8)
        Image.fromarray(clock).resize((clock.shape[1] * 4, clock.shape[0] * 4), Image.NEAREST).save(f"{a.prefix}-clock.png")
        b = spec["orb_bbox"]
        crops = [ref, shot, exp, np.repeat(np.clip(resid[..., None] * 32, 0, 255), 3, 2)]
        Image.fromarray(np.concatenate([c[b[1]:b[3], b[0]:b[2]] for c in crops], 1).astype(np.uint8)).save(f"{a.prefix}-orb.png")
    else:
        ob = [int(round(v)) for v in (ox + sx * 218, oy + sy * 122, ox + sx * 1119, oy + sy * 1017)]
        crops = [shot, exp, np.repeat(np.clip(resid[..., None] * 32, 0, 255), 3, 2)]
        Image.fromarray(np.concatenate([c[max(0, ob[1]):ob[3], max(0, ob[0]):ob[2]] for c in crops], 1).astype(np.uint8)).save(f"{a.prefix}-orb.png")

    report["pass"] = all(report[k]["pass"] for k in ("V-1", "V-2", "V-3", "background") if k in report and "pass" in report[k])
    json.dump(report, open(f"{a.prefix}-report.json", "w"), indent=1, ensure_ascii=False)
    for k in ("V-1", "V-2", "V-3", "background"):
        if k in report and "checks" in report[k]:
            print(k, "PASS" if report[k]["pass"] else "FAIL")
            for c in report[k]["checks"]:
                print(f"   {'ok ' if c['pass'] else 'BAD'} {c['name']}: {c['value']} (limit {c['limit']})")
    print("background", json.dumps(report["background"]))
    if "V-1" in report:
        print("whole frame", json.dumps(report["V-1"]["whole_frame"]))


if __name__ == "__main__":
    main()
