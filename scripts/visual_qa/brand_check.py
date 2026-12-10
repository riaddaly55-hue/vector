"""V.E.C.T.O.R. identity and visual-regression gates on rendered captures (docs/design/vector-design-system.md).

    brand_check.py report <out.json> <capture.png>...
    brand_check.py regress <baseline-dir> <diff-dir> <out.json> <capture.png>...
    brand_check.py baseline <baseline-dir> <capture.png>...

B-1 (identity): no cool or green light anywhere in the interface. A pixel is off-brand when it is clearly
    coloured (brightest channel >= 40 and chroma >= 24, both of 255) and its hue lies outside the warm band
    0-65 deg / 335-360 deg. Gate: zero off-brand pixels in every capture. Near-black and grey pixels are
    skipped because their hue is noise. The official Orb art is warm, but 17 of its own pixels are pale
    yellow-green or magenta under this rule; where the capture's metadata (<name>.json from canonical.cjs)
    gives the stage Orb's frame, a capture pixel is exempt when the art itself has such a pixel within two
    capture pixels of that spot. Exempt pixels are counted separately (art_exempt_px); nothing else is masked.
B-2 (accent, reported): share of the clearly coloured pixels whose hue is in the gold/amber band 20-55 deg.
B-3 (regression): each capture, reduced to half size with an area filter, against its committed lossless
    baseline of the same name. Fails when (a) more than 0.2 % of the pixels differ by more than 24 levels in
    any channel (layout and structure), (b) the mean absolute difference exceeds 1.5 levels, or (c) the mean
    absolute difference over the baseline's clearly coloured pixels exceeds 1 level (a drift of the accent or
    the glow that is too dim to trip (a)). Re-runs of the canonical capture differ by at most a few levels on a
    few dozen pixels (filter rounding), far below all three limits. On a failure the diff heat map is written
    to <diff-dir>/<name>-diff.png.

Needs numpy and Pillow (with WebP), the analysis environment of scripts/visual_qa/orb/README.md.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
ART = ROOT / "frontend/src/orb/assets/orb-identity-1330x1183.webp"
MIN_VALUE, MIN_CHROMA = 40, 24
WARM_MAX, WARM_MIN_WRAP = 65.0, 335.0
GOLD = (20.0, 55.0)
REGRESS_LEVEL, REGRESS_SHARE, REGRESS_MEAN, REGRESS_COLOUR = 24, 0.002, 1.5, 1.0


def load(path: Path) -> np.ndarray:
    return np.asarray(Image.open(path).convert("RGB"), dtype=np.int16)


def hue_chroma(rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    r, g, b = (rgb[..., i].astype(np.float64) for i in range(3))
    mx, mn = np.maximum(np.maximum(r, g), b), np.minimum(np.minimum(r, g), b)
    c = mx - mn
    safe = np.where(c == 0, 1, c)
    h = np.where(mx == r, ((g - b) / safe) % 6, np.where(mx == g, (b - r) / safe + 2, (r - g) / safe + 4)) * 60.0
    return np.where(c == 0, 0.0, h), c, mx


def off_brand(rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    h, c, v = hue_chroma(rgb)
    coloured = (v >= MIN_VALUE) & (c >= MIN_CHROMA)
    return coloured & (h > WARM_MAX) & (h < WARM_MIN_WRAP), coloured, h


def box_any(mask: np.ndarray, r: int) -> np.ndarray:
    """True where the (2r+1)-square around a pixel holds a True (dilation through an integral image)."""
    ii = np.pad(mask.astype(np.int32), ((1, 0), (1, 0))).cumsum(0).cumsum(1)
    hgt, wid = mask.shape
    y0 = np.clip(np.arange(hgt) - r, 0, hgt)[:, None]
    y1 = np.clip(np.arange(hgt) + r + 1, 0, hgt)[:, None]
    x0 = np.clip(np.arange(wid) - r, 0, wid)[None, :]
    x1 = np.clip(np.arange(wid) + r + 1, 0, wid)[None, :]
    return (ii[y1, x1] - ii[y0, x1] - ii[y1, x0] + ii[y0, x0]) > 0


def art_exempt(cool: np.ndarray, meta: dict | None) -> np.ndarray:
    """Capture pixels of `cool` that the stage Orb's own art explains (see B-1)."""
    frame = ((meta or {}).get("orb") or {}).get("frame")
    if not frame or not cool.any():
        return np.zeros_like(cool)
    fx, fy, sx, sy = (float(v) for v in frame)
    art_cool, _, _ = off_brand(load(ART))
    near = box_any(art_cool, max(1, int(np.ceil(2 / min(sx, sy)))))
    ys, xs = np.nonzero(cool)
    ax = np.floor((xs + 0.5 - fx) / sx).astype(int)
    ay = np.floor((ys + 0.5 - fy) / sy).astype(int)
    inside = (ax >= 0) & (ay >= 0) & (ax < near.shape[1]) & (ay < near.shape[0])
    hit = np.zeros(len(xs), dtype=bool)
    hit[inside] = near[ay[inside], ax[inside]]
    out = np.zeros_like(cool)
    out[ys[hit], xs[hit]] = True
    return out


def identity(rgb: np.ndarray, meta: dict | None = None) -> dict:
    cool, coloured, h = off_brand(rgb)
    exempt = art_exempt(cool, meta)
    cool = cool & ~exempt
    gold = coloured & (h >= GOLD[0]) & (h <= GOLD[1])
    n_col = int(coloured.sum())
    out: dict = {
        "coloured_px": n_col,
        "off_brand_px": int(cool.sum()),
        "art_exempt_px": int(exempt.sum()),
        "gold_share": round(float(gold.sum()) / n_col, 4) if n_col else 0.0,
    }
    if out["off_brand_px"]:
        ys, xs = np.nonzero(cool)
        out["off_brand_box"] = [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]
        hist, _ = np.histogram(h[cool], bins=[65, 90, 150, 200, 250, 300, 335])
        out["off_brand_hues"] = dict(zip(["yellow-green", "green", "cyan", "blue", "violet", "magenta"], map(int, hist)))
    out["B-1"] = {"pass": out["off_brand_px"] == 0}
    return out


def half(img: Image.Image) -> Image.Image:
    return img.resize((img.width // 2, img.height // 2), Image.Resampling.BOX)


def regress(base: Path, cur: Path, diff_dir: Path) -> dict:
    a = np.asarray(Image.open(base).convert("RGB"), dtype=np.int16)
    b = np.asarray(half(Image.open(cur).convert("RGB")), dtype=np.int16)
    if a.shape != b.shape:
        return {"pass": False, "error": f"size {b.shape[1]}x{b.shape[0]} != baseline {a.shape[1]}x{a.shape[0]}"}
    diff = np.abs(a - b)
    d = diff.max(axis=2)
    share = float((d > REGRESS_LEVEL).mean())
    mean = float(diff.mean())
    _, coloured, _ = off_brand(a)
    colour = float(diff[coloured].mean()) if coloured.any() else 0.0
    ok = share <= REGRESS_SHARE and mean <= REGRESS_MEAN and colour <= REGRESS_COLOUR
    res = {"pass": ok, "share_over_level": round(share, 5), "mean_abs": round(mean, 3), "mean_abs_coloured": round(colour, 3), "max": int(d.max())}
    if not ok:
        diff_dir.mkdir(parents=True, exist_ok=True)
        heat = np.clip(d * 4, 0, 255).astype(np.uint8)
        Image.fromarray(np.stack([heat, heat // 2, np.zeros_like(heat)], axis=2)).save(diff_dir / f"{cur.stem}-diff.png")
        res["diff"] = str(diff_dir / f"{cur.stem}-diff.png")
    return res


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 2
    cmd = argv[1]
    if cmd == "report":
        out, shots = Path(argv[2]), [Path(p) for p in argv[3:]]
        def meta(p: Path) -> dict | None:
            j = p.with_suffix(".json")
            return json.loads(j.read_text()) if j.exists() else None

        rep = {p.stem: identity(load(p), meta(p)) for p in shots}
        fails = [k for k, v in rep.items() if not v["B-1"]["pass"]]
        out.write_text(json.dumps({"gate": "B-1", "captures": rep, "failures": fails, "pass": not fails}, indent=1))
        for k, v in rep.items():
            print(f"{k:<24} B-1 {'PASS' if v['B-1']['pass'] else 'FAIL'}  off-brand px {v['off_brand_px']:>7}  art-exempt px {v['art_exempt_px']:>3}  gold share {v['gold_share']:.3f}")
        return 0 if not fails else 1
    if cmd == "regress":
        bdir, ddir, out, shots = Path(argv[2]), Path(argv[3]), Path(argv[4]), [Path(p) for p in argv[5:]]
        rep = {}
        for p in shots:
            base = bdir / f"{p.stem}.webp"
            if base.exists():
                rep[p.stem] = regress(base, p, ddir)
        missing = sorted({b.stem for b in bdir.glob("*.webp")} - set(rep))
        fails = [k for k, v in rep.items() if not v["pass"]] + [f"{m} (not captured)" for m in missing]
        out.write_text(json.dumps({"gate": "B-3", "baselines": rep, "failures": fails, "pass": not fails}, indent=1))
        for k, v in rep.items():
            print(f"{k:<24} B-3 {'PASS' if v['pass'] else 'FAIL'}  >{REGRESS_LEVEL} levels {v.get('share_over_level', '-')}  mean {v.get('mean_abs', '-')}  coloured {v.get('mean_abs_coloured', '-')}")
        for m in missing:
            print(f"{m:<24} B-3 FAIL  baseline has no capture")
        return 0 if not fails else 1
    if cmd == "baseline":
        bdir = Path(argv[2])
        bdir.mkdir(parents=True, exist_ok=True)
        for p in (Path(x) for x in argv[3:]):
            half(Image.open(p).convert("RGB")).save(bdir / f"{p.stem}.webp", "WEBP", lossless=True, quality=100, method=6)
            print("baseline", bdir / f"{p.stem}.webp")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
