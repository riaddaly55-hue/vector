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
- **Light flow.** In an idle capture, the light that runs through the fixed circuitry is tracked around the
  shell and the core (ratio of each frame to the exact art, sampled on a ring); its angular speed is compared
  with the design speeds, which come from the reference clip (spec section 5).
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
# design speeds of the light (frontend/src/orb/motion.ts STREAM_SPEED), degrees per second of flow
DESIGN_DEG_S = {"shell": -0.06 / 0.9 * 180 / np.pi, "core": 2.0}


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
        key = tuple(
            round(v, 4)
            for v in (fr["originX"], fr["originY"], fr["scaleX"], fr["scaleY"])
        )
        if key not in cache:
            e = emulate(art, key, (w, h))
            cache[key] = (e, orb_mask(e), silhouette(e))
        e, m, sil_e = cache[key]
        pl = orb["placement"]
        R = R95_ART * pl["scale"]
        # the Orb's own neighbourhood only (panels and windows elsewhere on the stage are not the Orb)
        yy, xx = np.mgrid[0:h, 0:w]
        near = np.hypot(xx + 0.5 - pl["x"], yy + 0.5 - pl["y"]) < 1.25 * R
        sel = m & near
        n = ncc(lum(img)[sel], lum(e)[sel])
        sil_f = silhouette(img * near[..., None])
        inter = (sil_f & sil_e & near).sum()
        union = ((sil_f | sil_e) & near).sum()
        iou = float(inter / union) if union else 1.0
        # strip under the Orb: from just below its silhouette to 0.35 R further down, across its width
        ys = np.nonzero(sil_e.any(axis=1))[0]
        xs = np.nonzero(sil_e.any(axis=0))[0]
        below = None
        # only on the home screen at rest: while the workspace leaves, its command bar and dock pass under the Orb
        ui = any(
            visible_fraction(els.get(k)) > 0.02
            for k in VIEW_ELEMENTS
            if k != "homeClock"
        )
        if f.get("view") == "home" and not ui and len(ys):
            y0 = ys.max() + 3
            y1 = min(h, int(y0 + 0.35 * R))
            if y1 > y0:
                below = float(img[y0:y1, xs.min() : xs.max() + 1].max())
        # light per ring (core to rim): mean luminance of the frame over that of the exact art
        rr = np.hypot(xx + 0.5 - pl["x"], yy + 0.5 - pl["y"]) / R
        li, le = lum(img), lum(e)
        rings = []
        for a, b in RINGS:
            mm = (rr >= a) & (rr < b) & (le > 8)
            rings.append(
                round(float(li[mm].mean() / max(1e-6, le[mm].mean())), 4)
                if mm.any()
                else 1.0
            )
        rows.append(
            {
                "i": f["i"],
                "t": f["now"],
                "exact": bool(orb.get("exact")),
                "ncc": round(n, 4),
                "iou": round(iou, 4),
                "below": below,
                "rings": rings,
            }
        )
    return rows


def ring(img, cx, cy, rad, n=1440):
    th = np.linspace(-np.pi, np.pi, n, endpoint=False)
    xs = cx - 0.5 + rad * np.cos(th)
    ys = cy - 0.5 + rad * np.sin(th)
    return ndimage.map_coordinates(img, [ys, xs], order=1)


def light_flow(cap_dir, frames, art):
    """Angular speed of the light that runs through the fixed circuitry, on rings in the shell and the core.

    Each ring is sampled in every frame (as a ratio to the exact art, so the circuitry itself divides out) into
    a kymograph, angle against motion time. The static part (the circuitry's residue and the small band
    rotations, which only oscillate) is removed by subtracting each angle's mean over time. A velocity scan then
    re-aligns the kymograph for each candidate speed v (an exact sub-sample shift in the Fourier domain) and
    measures how much coherent pattern survives the average: light that really travels at v adds up, all else
    averages out. The reported speed is the peak, with its prominence over the scan's median.
    """
    sel = [
        f
        for f in frames
        if (f.get("orb") or {}).get("uniforms")
        and f["orb"]["uniforms"].get("env", 0) >= 0.999
    ]
    if len(sel) < 30:
        return None
    pl = sel[0]["orb"]["placement"]
    fr = sel[0]["orb"]["frame"]
    img0 = load_rgb(os.path.join(cap_dir, sel[0]["file"]))
    e = (
        emulate(
            art,
            (fr["originX"], fr["originY"], fr["scaleX"], fr["scaleY"]),
            (img0.shape[1], img0.shape[0]),
        ).max(axis=2)
        / 255
    )
    R = R95_ART * pl["scale"]
    ts = np.array([f["orb"]["uniforms"]["time"] for f in sel])
    flow = np.array([f["orb"]["uniforms"]["flowPhase"] for f in sel])
    core_phase = np.array([f["orb"]["uniforms"]["corePhase"] for f in sel])
    n = 1440
    rings = {"shell": (0.8, 0.85, 0.9), "core": (0.12, 0.15, 0.18)}
    kym = {r: [] for rads in rings.values() for r in rads}
    for f in sel:
        a = load_rgb(os.path.join(cap_dir, f["file"])).max(axis=2) / 255
        ratio = np.clip(np.where(e > 0.06, (a + 0.03) / (e + 0.03), 1.0), 0.5, 2.0)
        for r, rows in kym.items():
            rows.append(ring(ratio, pl["x"], pl["y"], r * R, n))
    k = np.fft.rfftfreq(n, d=1.0 / n)  # cycles per turn
    speeds = np.linspace(-10, 10, 801)  # deg/s
    out = {}
    for name, rads in rings.items():
        power = np.zeros_like(speeds)
        for r in rads:
            K = np.array(kym[r])
            K = K - K.mean(axis=0, keepdims=True)
            K = K - K.mean(axis=1, keepdims=True)
            Fk = np.fft.rfft(K, axis=1)  # (T, n/2+1)
            Fk[:, 0] = 0
            Fk[:, k > 120] = (
                0  # finer than the light streams: residue of the fine circuitry
            )
            dt = (ts - ts[0])[:, None]
            for j in range(0, len(speeds), 50):
                v = speeds[j : j + 50]
                # shift row t by -v*t degrees: multiply by exp(+2 pi i k v t / 360)
                ph = np.exp(
                    2j
                    * np.pi
                    * k[None, None, :]
                    * v[:, None, None]
                    * dt[None, :, :]
                    / 360.0
                )
                avg = (Fk[None, :, :] * ph).mean(axis=1)
                power[j : j + 50] += (np.abs(avg) ** 2).sum(axis=1)
        i = int(np.argmax(power))
        motion_s = float(ts[-1] - ts[0])
        flow_rate = (
            float((flow[-1] - flow[0]) / motion_s)
            if name == "shell"
            else float((core_phase[-1] - core_phase[0]) / motion_s)
        )
        design = DESIGN_DEG_S[name] * flow_rate
        out[name] = {
            "measured_deg_s": round(float(speeds[i]), 3),
            "prominence": round(float(power[i] / np.median(power)), 2),
            "design_deg_s": round(design, 3),
            "flow_rate": round(flow_rate, 3),
            "frames": len(sel),
        }
    return out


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
        ious = [r["iou"] for r in rows]
        nccs = [r["ncc"] for r in rows]
        res["orb_summary"] = {
            "frames": len(rows),
            "ncc_min": min(nccs),
            "ncc_mean": round(float(np.mean(nccs)), 4),
            "iou_min": min(ious),
        }
        C.append(
            check(
                "Orb silhouette IoU vs the art, every frame",
                min(ious),
                ">= 0.97",
                min(ious) >= 0.97,
            )
        )
        C.append(
            check(
                "Orb NCC vs the art, mean over the sequence",
                round(float(np.mean(nccs)), 4),
                ">= 0.85",
                np.mean(nccs) >= 0.85,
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
        below = [r["below"] for r in rows if r["below"] is not None]
        if below:
            C.append(
                check(
                    "nothing under the Orb on the home screen (max)",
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

    if seq == "idle":
        res["light_flow"] = light_flow(cap_dir, frames, art)
        lf = res["light_flow"]
        if lf:
            # spec section 9.2: shell speed within +/-20 % of phase A (here scaled by the flow actually run),
            # core swirl within 0.5-3.5 deg/s; and in both a coherent travelling pattern, not noise
            sh, co = lf["shell"], lf["core"]
            m_s, d_s = sh["measured_deg_s"], sh["design_deg_s"]
            C.append(
                check(
                    "shell light runs counter-clockwise at the phase-A speed (deg/s, measured vs design)",
                    [m_s, d_s],
                    "same sign, within 20 %",
                    m_s * d_s > 0 and abs(m_s - d_s) <= 0.2 * abs(d_s),
                )
            )
            C.append(
                check(
                    "core light swirls clockwise within the clip's range (deg/s)",
                    co["measured_deg_s"],
                    "0.5 to 3.5",
                    0.5 <= co["measured_deg_s"] <= 3.5,
                )
            )
            C.append(
                check(
                    "the travelling light is a coherent pattern (scan peak over median)",
                    [sh["prominence"], co["prominence"]],
                    ">= 2 each",
                    sh["prominence"] >= 2 and co["prominence"] >= 2,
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
        if "orb_summary" in r:
            lines.append(
                f"- Orb over {r['orb_summary']['frames']} frames: NCC min {r['orb_summary']['ncc_min']}, mean {r['orb_summary']['ncc_mean']}; IoU min {r['orb_summary']['iou_min']}"
            )
        if r.get("stage_start_ms"):
            lines.append(
                f"- stage start times (ms after the wake key): {r['stage_start_ms']}"
            )
        if r.get("light_flow"):
            lines.append(f"- light flow: {r['light_flow']}")
        if r.get("timing"):
            lines.append(f"- timing: {json.dumps(r['timing'])}")
        lines.append("")
    with open(os.path.join(out_dir, "motion-report.md"), "w") as fh:
        fh.write("\n".join(lines))
    fails = [
        (r["capture"], c["name"]) for r in results for c in r["checks"] if not c["pass"]
    ]
    print(json.dumps({"captures": len(results), "fails": fails}, indent=1))


if __name__ == "__main__":
    main()
