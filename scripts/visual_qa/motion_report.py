"""Motion QA report: video, contact sheet and measured checks for captures made by motion_capture.cjs.

    python -I scripts/visual_qa/motion_report.py <out-dir> <capture-dir> [<capture-dir> ...]

A screenshot cannot prove an animation, so every check here reads the whole captured sequence:

- **Orb identity per frame.** Each frame's Orb is compared with the renderer's exact art at that frame's own
  placement (emulated as in compare_home.py): NCC over the Orb, silhouette IoU, and the brightest pixel in the
  strip under the Orb (no pedestal, base or floor: spec I-3, at most 19). Frames where a window or drawer covers
  the Orb are skipped.
- **No abrupt visibility.** For each tracked view element the visible fraction (opacity x the part not clipped)
  is followed frame by frame. Every appearance and disappearance must take at least 100 ms, and nothing may go
  from hidden to fully visible (or back) between two frames.
- **Cleanup.** After the sequence, no animation is left running, the animation wrapper tracks none, and the only
  render loops are the Orb's (home) and, in the workspaces, the voice waveform's.
- **Wake stages.** The controller's stage must run 1, 2, 3, 4, 5 and back to 0, in that order.
- **Reduced motion.** The Orb is the exact art in every frame and no tracked element moves or scales.
- **Structure motion and return** (Day 2.1). The renderer moves the art's own structure along the reference
  clip's measured stroke; no light travels through fixed circuitry any more. In every frame the shell's left
  limb, where the clip's stroke is strongest, is aligned with the exact art's (the turn on rings at 0.80-0.90 R
  that best matches them). The stroke must turn it counter-clockwise on screen, follow the stroke uniform the
  renderer reports, and be gone in every frame drawn at rest: those frames must be identical, pixel for pixel
  in the Orb's neighbourhood, to the first one, so nothing accumulates from cycle to cycle or after a burst.
  A capture that drew fewer than two frames at rest (the 0.06 s dwell can fall between frames at 15 fps)
  reports that comparison as not checked; the run fails unless at least one capture compares two or more.
  The comparison with the clip itself is the M-1 and M-2 gates' job (orb/m_gates.py).
- **Frame timing** (timing captures, real time): rAF intervals at rest, during a wake and on the way home, the
  Orb loop's own frame statistics, dropped frames (over 1.5 target intervals) and long frames (over 50 ms).

Writes <out>/<sequence>.mp4, <out>/<sequence>-sheet.png, <out>/motion-report.json and <out>/motion-report.md.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from itertools import pairwise

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from compare_home import BG_MAX, OFFICIAL, emulate, load_rgb, ncc, orb_mask

ART_PATH = os.path.join(OFFICIAL, "orb-identity-1330x1183.webp")
R95_ART = 417.5  # art px: r95 of the Orb in the art (frontend/src/orb/art.ts)
MIN_TRANSITION_MS = 100
# rAF loops allowed per view: the Orb everywhere, plus the Intelligence panel waveform in the workspaces
LOOPS_ALLOWED = {"home": 1, "workspaces": 2}
RINGS = ((0, 0.2), (0.2, 0.45), (0.45, 0.7), (0.7, 0.9), (0.9, 1.0))
# Light budget of the Orb (docs/design/vector-motion-system.md §3.4): breathing is +/-3-4 %, a burst +6.6 %
# at the shell (spec section 6.7); the wake's pulse may lift one ring by at most 20 % while it passes. More than
# that is bloom washing over the circuitry.
RING_LIGHT_MAX = 1.20
# While the structure moves (Day 2.1), the Orb may depart from the static art only as far as the reference clip
# departs from its own frame 1 over its stroke (clip frames 1-29, scripts/visual_qa/orb/identity_envelope.py):
# silhouette IoU at least 0.803 in every frame, NCC 0.518 on average. Frames without structural motion keep the
# Day 2 limits (IoU 0.97, NCC 0.85).
CLIP_IOU_MIN = 0.80
CLIP_NCC_MEAN = 0.52
VIEW_ELEMENTS = [
    "homeClock",
    "top",
    "rail",
    "system",
    "activity",
    "modules",
    "intelligence",
    "tasks",
    "knowledge",
    "command",
    "dock",
    "window",
    "screenLayer",
    "drawer",
    "drawerScrim",
]
# Structure motion (Day 2.1): rings in the shell, sampled over its left limb (screen angles, y down, so 180 is
# the left limb and a negative turn is counter-clockwise on screen); turns searched up to +/-25 degrees
SHELL_RINGS = (0.80, 0.85, 0.90)
LIMB_DEG = (150.0, 210.0)
TURN_MAX_DEG = 25.0
TURN_STEP_DEG = 0.05
# The reference clip's left limb turns -14.9 degrees on these rings over its stroke (clip frames 1-29, frame to
# frame with limb_turn and summed: the clip's texture changes too much for one comparison with frame 1). The
# renderer's peak turn must be within 20 % of it.
CLIP_LIMB_TURN_DEG = -14.9


def lum(a):
    return a @ np.array([0.299, 0.587, 0.114])


def visible_fraction(e):
    """Opacity x the fraction of the element's box left by its clip-path inset (1 when unclipped)."""
    if e is None or e == 0:
        return 0.0
    if not isinstance(e, dict):
        return float(e)
    v = float(e.get("opacity", 1))
    clip = e.get("clip") or "none"
    m = re.match(r"inset\(([^)]*)\)", clip)
    if m:
        w, h = max(1e-6, e["box"][2]), max(1e-6, e["box"][3])
        parts = m.group(1).split()
        vals = (parts + parts + parts + parts)[:4] if len(parts) == 1 else parts
        if len(parts) == 2:
            vals = [parts[0], parts[1], parts[0], parts[1]]
        elif len(parts) == 3:
            vals = [parts[0], parts[1], parts[2], parts[1]]

        def px(s, ref):
            s = s.strip()
            if s.endswith("%"):
                return float(s[:-1]) / 100 * ref
            return float(s.replace("px", "") or 0)

        t, r, b, left = px(vals[0], h), px(vals[1], w), px(vals[2], h), px(vals[3], w)
        v *= max(0.0, 1 - (t + b) / h) * max(0.0, 1 - (r + left) / w)
    return v


def transitions(times, vals):
    """Appearances and disappearances: (kind, start ms, end ms, duration ms, single-step jump)."""
    out = []
    n = len(vals)
    i = 0
    while i < n - 1:
        if vals[i] <= 0.02 and vals[i + 1] > 0.02:  # starts to appear
            j = i + 1
            while j < n and vals[j] < 0.98:
                j += 1
            if j < n:
                out.append(
                    ("appear", times[i], times[j], times[j] - times[i], j == i + 1)
                )
            i = j
            continue
        if vals[i] >= 0.98 and vals[i + 1] < 0.98:  # starts to disappear
            j = i + 1
            while j < n and vals[j] > 0.02:
                j += 1
            if j < n:
                out.append(
                    ("disappear", times[i], times[j], times[j] - times[i], j == i + 1)
                )
            i = j
            continue
        i += 1
    return out


def silhouette(img, th=BG_MAX):
    m = img.max(axis=2) > th
    m = ndimage.binary_closing(m, np.ones((7, 7), bool))
    return ndimage.binary_fill_holes(m)


def moving(orb):
    """Whether the renderer moved the art's structure in this frame (the idle stroke, a burst's spin or growth)."""
    u = orb.get("uniforms") or {}
    if orb.get("exact") or not u:
        return False
    return (
        abs(u.get("shell", 0.0)) > 1e-3
        or abs(u.get("inner", 0.0)) > 1e-3
        or abs(u.get("spin", 0.0)) > 1e-4
        or u.get("growth", 0.0) > 1e-4
    )


def orb_checks(cap_dir, frames, art):
    cache = {}
    rows = []
    for f in frames:
        orb = f.get("orb") or {}
        fr = orb.get("frame")
        els = f.get("els") or {}
        covered = any(
            visible_fraction(els.get(k)) > 0.02
            for k in ("window", "screenLayer", "drawer", "drawerScrim")
        )
        if not fr or covered:
            continue
        img = load_rgb(os.path.join(cap_dir, f["file"]))
        h, w = img.shape[:2]
        pl = orb["placement"]
        key = tuple(
            round(v, 4)
            for v in (fr["originX"], fr["originY"], fr["scaleX"], fr["scaleY"])
        )
        if key not in cache:
            e = emulate(art, key, (w, h))
            sil = silhouette(e)
            sy, sx = np.nonzero(sil)
            # the art's farthest reach from the Orb's centre: a turn of the shell keeps every point's radius, so
            # no moved structure can go farther (a burst's growth scales it)
            reach = float(np.hypot(sx + 0.5 - pl["x"], sy + 0.5 - pl["y"]).max())
            cache[key] = (e, orb_mask(e), sil, reach)
        e, m, sil_e, reach = cache[key]
        R = R95_ART * pl["scale"]
        u = orb.get("uniforms") or {}
        grow = 1.0 + max(0.0, float(u.get("growth", 0.0)))
        mov = moving(orb)
        # the Orb's own neighbourhood only (panels and windows elsewhere on the stage are not the Orb)
        yy, xx = np.mgrid[0:h, 0:w]
        dist = np.hypot(xx + 0.5 - pl["x"], yy + 0.5 - pl["y"])
        near = dist < 1.25 * R * grow
        sel = m & near
        n = ncc(lum(img)[sel], lum(e)[sel])
        sil_f = silhouette(img * near[..., None])
        inter = (sil_f & sil_e & near).sum()
        union = ((sil_f | sil_e) & near).sum()
        iou = float(inter / union) if union else 1.0
        # strip under the Orb, 0.35 R tall, across its width: at rest from just below the art's silhouette (spec
        # I-3: no pedestal, base or floor); while the structure moves, from just beyond the art's farthest reach
        # (grown by the burst), where the moved structure cannot be but a pedestal, base or floor would
        ys = np.nonzero(sil_e.any(axis=1))[0]
        xs = np.nonzero(sil_e.any(axis=0))[0]
        below = None
        below_from = None
        # only on the home screen at rest: while the workspace leaves, its command bar and dock pass under the Orb
        ui = any(
            visible_fraction(els.get(k)) > 0.02
            for k in VIEW_ELEMENTS
            if k != "homeClock"
        )
        if f.get("view") == "home" and not ui and len(ys):
            y0 = int(np.ceil(pl["y"] + reach * grow)) + 3 if mov else ys.max() + 3
            y1 = min(h, int(y0 + 0.35 * R))
            x0 = max(0, int(pl["x"] + (xs.min() - pl["x"]) * grow))
            x1 = min(w, int(pl["x"] + (xs.max() + 1 - pl["x"]) * grow) + 1)
            if y1 > y0:
                below = float(img[y0:y1, x0:x1].max())
                below_from = round((y0 - pl["y"]) / R, 4)
        # light per ring (core to rim): mean luminance over the ring of the frame (at the Orb's drawn size, so a
        # burst's growth does not carry the rim into the next ring) over that of the exact art
        li, le = lum(img), lum(e)
        rf, re = dist / (R * grow), dist / R
        rings = []
        for a, b in RINGS:
            mf, me = (rf >= a) & (rf < b), (re >= a) & (re < b)
            rings.append(round(float(li[mf].mean() / max(1e-6, le[me].mean())), 4))
        rows.append(
            {
                "i": f["i"],
                "t": f["now"],
                "exact": bool(orb.get("exact")),
                "moving": mov,
                "ncc": round(n, 4),
                "iou": round(iou, 4),
                "below": below,
                "below_from_R": below_from,
                "rings": rings,
            }
        )
    return rows


def arc(img, cx, cy, rad, th_deg):
    th = np.radians(th_deg)
    xs = cx - 0.5 + rad * np.cos(th)
    ys = cy - 0.5 + rad * np.sin(th)
    return ndimage.map_coordinates(img, [ys, xs], order=1)


def limb_turn(a, e, cx, cy, R):
    """Turn of the frame's left limb against the exact art's, in degrees (negative: counter-clockwise on screen).

    On each shell ring the frame's arc f(theta) is compared with the art's e(theta - d) for every candidate turn
    d (normalised cross-correlation, summed over the rings); the best d is refined by a parabola through its
    neighbours. Returns (turn, peak correlation).
    """
    th = np.arange(LIMB_DEG[0], LIMB_DEG[1], TURN_STEP_DEG)
    k = round(TURN_MAX_DEG / TURN_STEP_DEG)
    wide = LIMB_DEG[0] + (np.arange(len(th) + 2 * k) - k) * TURN_STEP_DEG
    score = np.zeros(2 * k + 1)
    for r in SHELL_RINGS:
        f = arc(a, cx, cy, r * R, th)
        f = (f - f.mean()) / (f.std() + 1e-9)
        ew = arc(e, cx, cy, r * R, wide)
        win = np.lib.stride_tricks.sliding_window_view(
            ew, len(th)
        )  # row j: e(theta + (j - k) step)
        win = (win - win.mean(axis=1, keepdims=True)) / (
            win.std(axis=1, keepdims=True) + 1e-9
        )
        score += (win @ f) / len(th)
    score /= len(SHELL_RINGS)
    j = int(np.argmax(score))
    off = 0.0
    if 0 < j < len(score) - 1:
        y0, y1, y2 = score[j - 1], score[j], score[j + 1]
        den = y0 - 2 * y1 + y2
        off = 0.5 * (y0 - y2) / den if den < 0 else 0.0
    # row j holds e(theta + (j - k) step): f(theta) = e(theta - d) means d = -(j - k) step
    return -(j - k + off) * TURN_STEP_DEG, float(score[j])


def structure_motion(cap_dir, frames, art):
    """The art's own structure moving along the clip's stroke (Day 2.1), and its exact return at rest.

    Frames are taken on the home screen at the home placement, with nothing covering the Orb. For each one the
    left limb's turn against the exact art is measured (limb_turn) next to the renderer's own stroke and burst
    uniforms. Frames the renderer drew at rest (the exact art: the dwell between idle cycles, and rest after a
    burst or a state) are compared pixel for pixel with the first of them in the Orb's neighbourhood (1.25 R):
    any difference would be a transformation left over from an earlier cycle.
    """
    sel = []
    for f in frames:
        orb = f.get("orb") or {}
        els = f.get("els") or {}
        covered = any(
            visible_fraction(els.get(k)) > 0.02
            for k in ("window", "screenLayer", "drawer", "drawerScrim")
        )
        if orb.get("frame") and orb.get("placement") and not covered:
            sel.append(f)
    if len(sel) < 10:
        return None
    # the most common placement (the home one)
    keys = [
        tuple(
            round(v, 3) for v in (f["orb"]["placement"][c] for c in ("x", "y", "scale"))
        )
        for f in sel
    ]
    home = max(set(keys), key=keys.count)
    sel = [f for f, key in zip(sel, keys, strict=True) if key == home]
    f0 = sel[0]
    fr, pl = f0["orb"]["frame"], f0["orb"]["placement"]
    img0 = load_rgb(os.path.join(cap_dir, f0["file"]))
    h, w = img0.shape[:2]
    e = lum(
        emulate(art, (fr["originX"], fr["originY"], fr["scaleX"], fr["scaleY"]), (w, h))
    )
    R = R95_ART * pl["scale"]
    yy, xx = np.mgrid[0:h, 0:w]
    near = np.hypot(xx + 0.5 - pl["x"], yy + 0.5 - pl["y"]) < 1.25 * R
    rows = []
    rest_ref = None
    rest_diff = []
    for f in sel:
        img = load_rgb(os.path.join(cap_dir, f["file"]))
        u = f["orb"].get("uniforms") or {}
        turn, corr = limb_turn(lum(img), e, pl["x"], pl["y"], R)
        exact = bool(f["orb"].get("exact"))
        row = {
            "i": f["i"],
            "t": f["now"],
            "exact": exact,
            "turn_deg": round(turn, 3),
            "corr": round(corr, 4),
            "shell": round(float(u.get("shell", 0.0)), 4),
            "spin": round(float(u.get("spin", 0.0)), 4),
            "growth": round(float(u.get("growth", 0.0)), 4),
        }
        if exact:
            if rest_ref is None:
                rest_ref = (f["i"], img)
            else:
                d = np.abs(img.astype(int) - rest_ref[1].astype(int))[near].max()
                rest_diff.append({"i": f["i"], "max_diff": int(d)})
        rows.append(row)
    # the idle stroke alone (no burst spin or growth in the frame)
    idle = [r for r in rows if abs(r["spin"]) < 1e-4 and r["growth"] < 1e-4]
    turns = np.array([r["turn_deg"] for r in idle])
    shell = np.array([r["shell"] for r in idle])
    fit = None
    if len(idle) >= 10 and shell.std() > 0:
        slope = float(
            (turns * shell).sum() / (shell * shell).sum()
        )  # through the origin: no stroke, no turn
        fit = {
            "deg_per_unit_stroke": round(slope, 3),
            "pearson": round(float(np.corrcoef(turns, shell)[0, 1]), 4),
            "residual_rms_deg": round(
                float(np.sqrt(np.mean((turns - slope * shell) ** 2))), 3
            ),
        }
    rest = [r for r in rows if r["exact"]]
    return {
        "frames": len(rows),
        "rest_frames": [r["i"] for r in rest],
        "rest_reference": rest_ref[0] if rest_ref else None,
        "rest_max_diff": max((d["max_diff"] for d in rest_diff), default=None),
        "rest_turn_max_deg": round(
            max((abs(r["turn_deg"]) for r in rest), default=0.0), 3
        ),
        "peak_turn_deg": round(float(turns[np.argmax(np.abs(turns))]), 3)
        if len(turns)
        else None,
        "stroke_fit": fit,
        "rows": rows,
    }


def interval_stats(ts, target):
    d = np.diff(np.array(ts, dtype=float))
    if not len(d):
        return None
    return {
        "frames": len(d),
        "fps": round(float(1000 / d.mean()), 2),
        "p50_ms": round(float(np.percentile(d, 50)), 2),
        "p95_ms": round(float(np.percentile(d, 95)), 2),
        "p99_ms": round(float(np.percentile(d, 99)), 2),
        "max_ms": round(float(d.max()), 2),
        "dropped": int((d > 1.5 * target).sum()),
        "long_50ms": int((d > 50).sum()),
    }


def contact_sheet(cap_dir, frames, out_png, n=12, width=480):
    if not frames:
        return
    idx = np.unique(
        np.linspace(0, len(frames) - 1, min(n, len(frames))).round().astype(int)
    )
    t0 = frames[0]["now"]
    tiles = []
    for i in idx:
        f = frames[i]
        im = Image.open(os.path.join(cap_dir, f["file"])).convert("RGB")
        im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
        d = ImageDraw.Draw(im)
        s = f.get("snapshot") or {}
        d.text(
            (6, im.height - 16),
            f"{f['now'] - t0:6.0f} ms  {f.get('label', '')}  stage {s.get('stage', '-')}  {s.get('state', '')}",
            fill=(255, 210, 140),
        )
        tiles.append(im)
    cols = 4
    rows = (len(tiles) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * width, rows * tiles[0].height))
    for k, im in enumerate(tiles):
        sheet.paste(im, ((k % cols) * width, (k // cols) * tiles[0].height))
    sheet.save(out_png)


def video(cap_dir, fps, out_mp4):
    if not shutil.which("ffmpeg"):
        return None
    codec = ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20"]
    enc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-encoders"],
        check=False,
        capture_output=True,
        text=True,
    ).stdout
    if "libx264" not in enc:
        codec = ["-c:v", "mpeg4", "-q:v", "3", "-pix_fmt", "yuv420p"]
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-y",
        "-framerate",
        f"{fps:g}",
        "-i",
        os.path.join(cap_dir, "f%04d.png"),
        *codec,
        out_mp4,
    ]
    r = subprocess.run(cmd, check=False, capture_output=True, text=True)
    return out_mp4 if r.returncode == 0 else r.stderr[-400:]


def check(name, value, limit, ok):
    return {"name": name, "value": value, "limit": limit, "pass": bool(ok)}


REST_CHECK = (
    "frames drawn at rest are identical to the first one in the Orb's neighbourhood "
    "(max difference, 0-255; nothing accumulates between cycles or after a burst)"
)


def analyse(cap_dir, out_dir, art):
    with open(os.path.join(cap_dir, "frames.json")) as fh:
        data = json.load(fh)
    seq = data["sequence"]
    tag = os.path.basename(os.path.normpath(cap_dir))
    frames = data["frames"]
    res = {
        "capture": tag,
        "sequence": seq,
        "fps": data["fps"],
        "lang": data["lang"],
        "reduced": data["reduced"],
        "tier": data["tier"],
        "frames": len(frames),
        "errors": data["errors"],
        "checks": [],
    }
    C = res["checks"]
    C.append(check("no page errors", len(data["errors"]), 0, not data["errors"]))
    if seq == "timing":
        t = data["timing"]
        res["timing"] = {
            "gl_renderer": t["glRenderer"],
            "cpu_throttle": t["cpuThrottle"],
            "raf_rest": interval_stats(t["restRaf"], 1000 / 60),
            "raf_wake": interval_stats(t["wakeRaf"], 1000 / 60),
            "raf_home": interval_stats(t["homeRaf"], 1000 / 60),
            "orb_rest": t["restOrb"],
            "orb_wake": t["wakeOrb"],
            "after": t["after"],
            "heap_bytes": t["heap"],
        }
        after = t["after"]
        # a count (older captures recorded the list of animations)
        left = after["animations"]
        left = left if isinstance(left, int) else len(left)
        C.append(check("animations left after wake + home", left, 0, left == 0))
        C.append(
            check(
                "render loops left on the home screen (the Orb's only)",
                after["loops"],
                "<= 1",
                after["loops"] <= 1,
            )
        )
        return res

    if frames:
        video(cap_dir, data["fps"], os.path.join(out_dir, f"{tag}.mp4"))
        contact_sheet(cap_dir, frames, os.path.join(out_dir, f"{tag}-sheet.png"))

    # Orb identity in every frame
    rows = orb_checks(cap_dir, frames, art)
    res["orb"] = rows
    if rows:
        still = [r for r in rows if not r["moving"]]
        mov = [r for r in rows if r["moving"]]
        res["orb_summary"] = {
            "frames": len(rows),
            "moving": len(mov),
            "ncc_min": min(r["ncc"] for r in rows),
            "ncc_mean": round(float(np.mean([r["ncc"] for r in rows])), 4),
            "iou_min": min(r["iou"] for r in rows),
        }
        # frames where the structure is not moved: the art itself, as on Day 2
        if still:
            C.append(
                check(
                    "Orb silhouette IoU vs the art, every frame without structural motion",
                    min(r["iou"] for r in still),
                    ">= 0.97",
                    min(r["iou"] for r in still) >= 0.97,
                )
            )
            C.append(
                check(
                    "Orb NCC vs the art, mean over the frames without structural motion",
                    round(float(np.mean([r["ncc"] for r in still])), 4),
                    ">= 0.85",
                    np.mean([r["ncc"] for r in still]) >= 0.85,
                )
            )
        # frames where it moves: no further from the art than the reference clip is from its own frame 1
        if mov:
            C.append(
                check(
                    "Orb silhouette IoU vs the art, every frame in motion (the clip's own minimum)",
                    min(r["iou"] for r in mov),
                    f">= {CLIP_IOU_MIN}",
                    min(r["iou"] for r in mov) >= CLIP_IOU_MIN,
                )
            )
            C.append(
                check(
                    "Orb NCC vs the art, mean over the frames in motion (the clip's own mean)",
                    round(float(np.mean([r["ncc"] for r in mov])), 4),
                    f">= {CLIP_NCC_MEAN}",
                    np.mean([r["ncc"] for r in mov]) >= CLIP_NCC_MEAN,
                )
            )
        peak = max(max(r["rings"]) for r in rows)
        res["orb_summary"]["ring_light_max"] = peak
        C.append(
            check(
                "Orb light per ring vs the art, every frame (bloom budget)",
                peak,
                f"<= {RING_LIGHT_MAX}",
                peak <= RING_LIGHT_MAX,
            )
        )
        exact = [r for r in rows if r["exact"]]
        if exact:
            C.append(
                check(
                    "exact frames match the art (NCC)",
                    min(r["ncc"] for r in exact),
                    ">= 0.99",
                    min(r["ncc"] for r in exact) >= 0.99,
                )
            )
        for label, group in (
            ("at rest, just below the art's silhouette", still),
            ("in motion, beyond the art's farthest reach", mov),
        ):
            below = [r["below"] for r in group if r["below"] is not None]
            if below:
                C.append(
                    check(
                        f"nothing under the Orb on the home screen, {label} (max)",
                        max(below),
                        f"<= {BG_MAX}",
                        max(below) <= BG_MAX,
                    )
                )
        if data["reduced"]:
            C.append(
                check(
                    "reduced motion: the Orb is the exact art in every frame",
                    sum(not r["exact"] for r in rows),
                    0,
                    all(r["exact"] for r in rows),
                )
            )

    # abrupt visibility
    times = [f["now"] for f in frames]
    abrupt = []
    trans = {}
    for k in VIEW_ELEMENTS:
        vals = [visible_fraction((f.get("els") or {}).get(k)) for f in frames]
        tr = transitions(times, vals)
        if tr:
            trans[k] = [
                {
                    "kind": a,
                    "start": round(s - times[0]),
                    "ms": round(d),
                    "single_step": j,
                }
                for a, s, _e, d, j in tr
            ]
        abrupt += [
            f"{k} {a} in {d:.0f} ms"
            for a, _s, _e, d, j in tr
            if d < MIN_TRANSITION_MS or j
        ]
    res["transitions"] = trans
    C.append(
        check(
            f"every appearance and disappearance takes >= {MIN_TRANSITION_MS} ms",
            abrupt or "none",
            "none",
            not abrupt,
        )
    )

    if data["reduced"]:
        moved = []
        for f in frames:
            for k, e in (f.get("els") or {}).items():
                if (
                    isinstance(e, dict)
                    and k in VIEW_ELEMENTS
                    and (
                        e.get("translate") not in ("none", "0px", "0px 0px")
                        or e.get("scale") not in ("none", "1")
                    )
                ):
                    moved.append(k)
        C.append(
            check(
                "reduced motion: no tracked element travels or scales",
                sorted(set(moved)) or "none",
                "none",
                not moved,
            )
        )

    # wake stages in order
    if seq == "wake":
        st = [f["snapshot"]["stage"] for f in frames]
        seen = [s for i, s in enumerate(st) if i == 0 or s != st[i - 1]]
        res["stages"] = seen
        firsts = {
            s: round(frames[st.index(s)]["now"] - frames[1]["now"])
            for s in set(st)
            if s
        }
        res["stage_start_ms"] = dict(sorted(firsts.items()))
        if data["reduced"]:
            # reduced motion: one short fade, so the stages may collapse, but never run backwards
            ok = (
                seen[0] == 0
                and seen[-1] == 0
                and 1 in seen
                and all(b > a for a, b in pairwise(seen[1:-1]))
            )
            C.append(
                check(
                    "wake stages in order, then rest (reduced motion may merge them)",
                    seen,
                    "rising, 0 at the end",
                    ok,
                )
            )
        else:
            C.append(
                check(
                    "wake stages run 1-2-3-4-5 then rest",
                    seen,
                    "[0, 1, 2, 3, 4, 5, 0]",
                    seen == [0, 1, 2, 3, 4, 5, 0],
                )
            )

    # cleanup at the end of the sequence
    last = frames[-1] if frames else None
    if last:
        C.append(
            check(
                "no animation left in the document at the end",
                last["animations"],
                0,
                last["animations"] == 0,
            )
        )
        C.append(
            check(
                "animation wrapper tracks none at the end",
                last["live"],
                0,
                last["live"] == 0,
            )
        )
        # the Orb's loop everywhere; the Intelligence panel's waveform only while the workspaces are shown
        allowed = LOOPS_ALLOWED.get(last.get("view") or "home", 1)
        C.append(
            check(
                f"render loops at the end ({last.get('view') or 'home'}: Orb"
                + (" + waveform)" if allowed > 1 else " only)"),
                last["loops"],
                f"<= {allowed}",
                last["loops"] <= allowed,
            )
        )
        gum = last.get("gum")
        if gum is not None:
            C.append(
                check(
                    "camera/microphone never requested (getUserMedia calls)",
                    gum,
                    0,
                    gum == 0,
                )
            )

    # the structure's own motion and its exact return (Day 2.1): idle and state captures on the home screen
    if seq in ("idle", "states") and not data["reduced"]:
        sm = structure_motion(cap_dir, frames, art)
        res["structure_motion"] = sm
        if sm:
            rest = sm["rest_frames"]
            if len(rest) >= 2:
                C.append(
                    check(
                        REST_CHECK,
                        sm["rest_max_diff"],
                        0,
                        sm["rest_max_diff"] == 0,
                    )
                )
            else:
                # the 0.06 s dwell can fall between two frames at 15 fps: nothing to compare in this capture
                # (the run as a whole fails below unless some capture compares two or more rest frames)
                res.setdefault("not_checked", []).append(
                    f"{REST_CHECK}: {len(rest)} frame drawn at rest in this capture, nothing to compare"
                )
            fit = sm["stroke_fit"]
            if fit:
                C.append(
                    check(
                        "the stroke turns the shell's left limb counter-clockwise as far as the clip's does "
                        "(peak, degrees)",
                        [sm["peak_turn_deg"], CLIP_LIMB_TURN_DEG],
                        "same sign, within 20 %",
                        sm["peak_turn_deg"] * CLIP_LIMB_TURN_DEG > 0
                        and abs(sm["peak_turn_deg"] - CLIP_LIMB_TURN_DEG)
                        <= 0.2 * abs(CLIP_LIMB_TURN_DEG),
                    )
                )
                C.append(
                    check(
                        "the limb's turn follows the renderer's stroke (Pearson r over the idle frames)",
                        fit["pearson"],
                        "<= -0.95",
                        fit["pearson"] <= -0.95,
                    )
                )
    return res


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(2)
    out_dir = sys.argv[1]
    os.makedirs(out_dir, exist_ok=True)
    art = load_rgb(ART_PATH)
    results = [analyse(d, out_dir, art) for d in sys.argv[2:]]
    with open(os.path.join(out_dir, "motion-report.json"), "w") as fh:
        json.dump(results, fh, indent=1)
    lines = ["# Motion QA report", ""]
    for r in results:
        lines.append(
            f"## {r['capture']} ({r['sequence']}, {r['fps']} fps, {r['lang']}{', reduced motion' if r['reduced'] else ''}, tier {r['tier']})"
        )
        lines.append("")
        for c in r["checks"]:
            lines.append(
                f"- {'PASS' if c['pass'] else 'FAIL'} {c['name']}: {c['value']} (limit {c['limit']})"
            )
        for note in r.get("not_checked", []):
            lines.append(f"- NOT CHECKED {note}")
        if "orb_summary" in r:
            lines.append(
                f"- Orb over {r['orb_summary']['frames']} frames: NCC min {r['orb_summary']['ncc_min']}, mean {r['orb_summary']['ncc_mean']}; IoU min {r['orb_summary']['iou_min']}"
            )
        if r.get("stage_start_ms"):
            lines.append(
                f"- stage start times (ms after the wake key): {r['stage_start_ms']}"
            )
        sm = r.get("structure_motion")
        if sm:
            lines.append(
                f"- structure motion: {sm['frames']} frames; peak limb turn {sm['peak_turn_deg']} deg; "
                f"stroke fit {sm['stroke_fit']}; rest frames {sm['rest_frames']} "
                f"(max difference {sm['rest_max_diff']} against frame {sm['rest_reference']})"
            )
        if r.get("timing"):
            lines.append(f"- timing: {json.dumps(r['timing'])}")
        lines.append("")
    with open(os.path.join(out_dir, "motion-report.md"), "w") as fh:
        fh.write("\n".join(lines))
    fails = [
        (r["capture"], c["name"]) for r in results for c in r["checks"] if not c["pass"]
    ]
    # the return to the exact art must be shown by at least one capture whenever the structure moves
    rest_checked = [r["capture"] for r in results for c in r["checks"] if c["name"] == REST_CHECK]
    if any(r.get("structure_motion") for r in results) and not rest_checked:
        fails.append(("all captures", f"{REST_CHECK}: no capture drew two or more frames at rest"))
    print(json.dumps({"captures": len(results), "fails": fails, "rest_identity_checked_on": rest_checked}, indent=1))


if __name__ == "__main__":
    main()
