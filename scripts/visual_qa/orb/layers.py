"""Image-derived animation layers of the official Orb art (analysis tool; also writes the renderer's layer map).

    python -I layers.py <orb-identity-1330x1183.webp> <out dir> [<layer map png to write>]

Decomposes the official art into six soft layers that sum to exactly 1 at every pixel, so that moving each
layer by its own displacement and adding them back gives the art itself when every displacement is 0. No
geometry is generated: every layer is the art's own pixels times a weight computed from the art.

    core        the central swirl (r < 0.17-0.27 R)
    filaments   inner energy filaments: the inner band's structures that are not long tangential curves
    circles     internal circular structures: broad arcs (bright and coherent at 8 px scale), each kept whole
    rings       middle circuitry rings: the middle band, except radial ribs reaching into it
    ribs        outer radial ribs: the outer shell (r > 0.66-0.76 R) and the radial ribs of the middle band
    particles   existing particles and luminous details: bright dots shorter than 11 px in every direction

Radii are in r95 units (ORB_ART.radius = 417.5 art px) about ORB_ART.anchor; the band edges sit in the
dark gaps of the art's radial brightness profile. Orientation comes from the structure tensor of the art's
luminance (max of R, G, B): radialness = |sin(gradient angle - polar angle)| is 1 on a radial rib and 0 on
a tangential ring. Particles are the luminance minus its largest opening by 11 px line segments in eight
directions, the classic morphological dot detector.

Outputs in <out dir>: layers.npz (the six weights at full resolution, plus the motion weight), one preview
per layer (the art times the weight) and a contact sheet. With a third argument it also writes the
renderer's layer map at half resolution: R = the motion weight, G = particles (16 levels, enough for their
twinkle), B = each particle's identity (8 k, k = 1..31, hashed from its centroid, on the particle and the
pixels around it that are nearer to it than to any other particle, so that one particle's twinkle never mixes
with another's; 0 elsewhere).
A .webp name writes lossless WebP, anything else PNG.

The reference clip shows two motion systems (measure_layers.py): the core, filaments and circles drift right
and swirl clockwise, while the rings and ribs turn counter-clockwise on the left limb. The renderer moves
every pixel by one continuous displacement field, mix(inner field, shell field, motion weight). The motion
weight is the shell group's share (rings and ribs, with the particles on them), smoothed by a Gaussian of
MOTION_SIGMA art px. Blending displacements rather than colours means that two layers can never slide apart:
no holes open and nothing is doubled, whatever the fields do. The smoothing keeps the blended field free of
folds where the circles end inside the shell.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import cv2
import numpy as np

ANCHOR = (645.5, 564.24)  # ORB_ART.anchor, edge convention (pixel i spans [i, i+1])
RADIUS = 417.5  # ORB_ART.radius
LAYERS = ("core", "filaments", "circles", "rings", "ribs", "particles")
MOTION_SIGMA = 16.0  # art px (0.038 R): the motion weight's smoothing


def smoothstep(e0: float, e1: float, x: np.ndarray) -> np.ndarray:
    t = np.clip((x - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def line_kernel(length: int, angle_deg: float) -> np.ndarray:
    k = np.zeros((length, length), np.uint8)
    c = (length - 1) / 2
    a = np.radians(angle_deg)
    for s in np.linspace(-c, c, 4 * length):
        k[int(round(c + s * np.sin(a))), int(round(c + s * np.cos(a)))] = 1
    return k


def decompose(bgr: np.ndarray) -> dict[str, np.ndarray]:
    h, w = bgr.shape[:2]
    lum = bgr.max(axis=2).astype(np.float32) / 255.0
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    dx = (xx - (ANCHOR[0] - 0.5)) / RADIUS
    dy = (yy - (ANCHOR[1] - 0.5)) / RADIUS
    r = np.hypot(dx, dy)
    theta = np.arctan2(dy, dx)

    # structure tensor: gradient at sigma 1 px, integrated over sigma 4 px
    ls = cv2.GaussianBlur(lum, (0, 0), 1.0)
    gx = cv2.Sobel(ls, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(ls, cv2.CV_32F, 0, 1, ksize=3)
    jxx = cv2.GaussianBlur(gx * gx, (0, 0), 4.0)
    jxy = cv2.GaussianBlur(gx * gy, (0, 0), 4.0)
    jyy = cv2.GaussianBlur(gy * gy, (0, 0), 4.0)
    root = np.sqrt((jxx - jyy) ** 2 + 4 * jxy**2)
    coherence = (root / (jxx + jyy + 1e-6)) ** 2  # ((l1 - l2) / (l1 + l2))^2
    grad_angle = 0.5 * np.arctan2(2 * jxy, jxx - jyy)
    radialness = np.abs(np.sin(grad_angle - theta))
    strength = np.sqrt(coherence)
    rib = strength * smoothstep(0.55, 0.85, radialness)

    # the internal circles are large structures: bundles of strands that stay bright and coherent at a coarse
    # scale (sigma 8 px). Each connected arc with at least 30 % of its area inside 0.5 R is one structure and
    # stays whole, out to 0.8 R (the crescent arc is not centred on the anchor and its tail reaches 0.71 R).
    jxx8 = cv2.GaussianBlur(gx * gx, (0, 0), 8.0)
    jxy8 = cv2.GaussianBlur(gx * gy, (0, 0), 8.0)
    jyy8 = cv2.GaussianBlur(gy * gy, (0, 0), 8.0)
    coh8 = (np.sqrt((jxx8 - jyy8) ** 2 + 4 * jxy8**2) / (jxx8 + jyy8 + 1e-6)) ** 2
    broad = cv2.GaussianBlur(lum, (0, 0), 5.0)
    arc_score = np.sqrt(coh8) * smoothstep(0.2, 0.4, broad)
    n, label, stats, _ = cv2.connectedComponentsWithStats(((arc_score > 0.4) & (r < 0.8)).astype(np.uint8), 8)
    inner_share = np.bincount(label.ravel(), weights=(r < 0.5).ravel().astype(np.float64), minlength=n) / np.maximum(stats[:, 4], 1)
    keep_arc = (inner_share >= 0.3) & (stats[:, 4] >= 300)
    keep_arc[0] = False
    arcs = np.clip(cv2.GaussianBlur(keep_arc[label].astype(np.float32), (0, 0), 2.0) * 1.5, 0.0, 1.0)
    arcs *= 1.0 - smoothstep(0.74, 0.80, r)

    # particles: brighter than every 11 px line through them
    opened = np.max([cv2.morphologyEx(lum, cv2.MORPH_OPEN, line_kernel(11, a)) for a in np.arange(0, 180, 22.5)], axis=0)
    dots = (lum - opened) * smoothstep(0.30, 0.55, lum)
    particles = smoothstep(0.06, 0.20, dots)
    particles = np.clip(cv2.GaussianBlur(particles, (0, 0), 0.8) * 1.6, 0.0, 1.0)

    # radial bands (a partition of unity)
    b_core = 1.0 - smoothstep(0.17, 0.27, r)
    b_inner = smoothstep(0.17, 0.27, r) - smoothstep(0.50, 0.58, r)
    b_mid = smoothstep(0.50, 0.58, r) - smoothstep(0.66, 0.76, r)
    b_outer = smoothstep(0.66, 0.76, r)

    # radial ribs reaching into the upper middle band belong to the shell
    reach = cv2.GaussianBlur(rib, (0, 0), 2.0) * smoothstep(0.56, 0.66, r)
    core = b_core
    circles = arcs * (1.0 - b_core)
    rest = 1.0 - arcs
    filaments = b_inner * rest
    rings = b_mid * (1.0 - reach) * rest
    ribs = (b_outer + b_mid * reach) * rest

    keep = 1.0 - particles
    out = {
        "core": core * keep,
        "filaments": filaments * keep,
        "circles": circles * keep,
        "rings": rings * keep,
        "ribs": ribs * keep,
        "particles": particles,
        # motion groups: the shell (rings and ribs) and the inner body (core, filaments, circles); the
        # particles move with the layer they sit on
        "shell_group": rings + ribs,
        "motion": cv2.GaussianBlur((b_mid + b_outer) * rest, (0, 0), MOTION_SIGMA),
        "arcs": arcs,
        "radius": r,
        "radialness": radialness,
        "coherence": coherence,
    }
    total = sum(out[k] for k in LAYERS)
    assert np.allclose(total, 1.0, atol=1e-5), float(np.abs(total - 1).max())
    return out


def particle_ids(particles: np.ndarray) -> np.ndarray:
    """The identity (8 k, k = 1..31) of the nearest particle, a hash of its centroid, on and around every
    particle (4 px beyond its core, which covers its soft edge); 0 elsewhere, which keeps the map small."""
    mask = (particles > 0.25).astype(np.uint8)
    # the zero pixels of the input are the features: each particle, and every pixel closest to it, gets one label
    _, near = cv2.distanceTransformWithLabels(1 - mask, cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_CCOMP)
    on = mask.astype(bool)
    n = int(near.max()) + 1
    count = np.bincount(near[on], minlength=n).astype(np.float64)
    yy, xx = np.nonzero(on)
    cx = np.bincount(near[on], weights=xx, minlength=n) / np.maximum(count, 1)
    cy = np.bincount(near[on], weights=yy, minlength=n) / np.maximum(count, 1)
    key = (np.round(cx).astype(np.uint64) * np.uint64(73856093)) ^ (np.round(cy).astype(np.uint64) * np.uint64(19349663))
    # 31 identities, stored as multiples of 8: enough that neighbours rarely share one, and the map stays small
    ident = (8 * (1 + (key * np.uint64(2654435761) >> np.uint64(13)) % np.uint64(31))).astype(np.uint8)
    near_dot = cv2.dilate(mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))).astype(bool)
    return np.where(near_dot, ident[near], 0).astype(np.uint8)


def main() -> int:
    art_path, out_dir = sys.argv[1], Path(sys.argv[2])
    out_dir.mkdir(parents=True, exist_ok=True)
    data = Path(art_path).read_bytes()
    bgr = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    lay = decompose(bgr)
    np.savez_compressed(out_dir / "layers.npz", **{k: lay[k].astype(np.float32) for k in (*LAYERS, "shell_group", "motion", "arcs")})
    lum = bgr.max(axis=2).astype(np.float32)
    stats = {"art_sha256": hashlib.sha256(data).hexdigest(), "layers": {}}
    tiles = []
    for k in LAYERS:
        wgt = lay[k]
        stats["layers"][k] = {
            "area_weight_px": round(float(wgt.sum()), 1),
            "light_share": round(float((wgt * lum).sum() / lum.sum()), 4),
        }
        img = (bgr.astype(np.float32) * wgt[..., None]).clip(0, 255).astype(np.uint8)
        cv2.imwrite(str(out_dir / f"layer_{k}.png"), img)
        tile = cv2.resize(img, (532, 473), interpolation=cv2.INTER_AREA)
        cv2.putText(tile, k, (12, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2, cv2.LINE_AA)
        tiles.append(tile)
    sheet = np.vstack([np.hstack(tiles[0:3]), np.hstack(tiles[3:6])])
    cv2.imwrite(str(out_dir / "layers_sheet.png"), sheet)
    # every layer in its own colour, to check that the classification follows the art's structures
    colours = {"core": (255, 255, 255), "filaments": (0, 200, 255), "circles": (255, 120, 0), "rings": (0, 255, 0), "ribs": (255, 0, 255), "particles": (0, 255, 255)}
    tint = sum(lay[k][..., None] * np.array(colours[k], np.float32) for k in LAYERS)
    cv2.imwrite(str(out_dir / "layers_colour.png"), (tint * (lum[..., None] / 255.0)).clip(0, 255).astype(np.uint8))
    if len(sys.argv) > 3:
        h, w = bgr.shape[:2]
        size = ((w + 1) // 2, (h + 1) // 2)
        motion = cv2.resize(lay["motion"], size, interpolation=cv2.INTER_AREA)
        dots = np.round(cv2.resize(lay["particles"], size, interpolation=cv2.INTER_AREA) * 15.0) / 15.0
        ident = cv2.resize(particle_ids(lay["particles"]), size, interpolation=cv2.INTER_NEAREST)
        rgb = np.dstack([motion, dots, ident.astype(np.float32) / 255.0])[..., ::-1]  # OpenCV writes BGR
        img = (rgb * 255.0 + 0.5).clip(0, 255).astype(np.uint8)
        if sys.argv[3].endswith(".webp"):
            ok, buf = cv2.imencode(".webp", img, [cv2.IMWRITE_WEBP_QUALITY, 101])  # above 100: lossless
            back = cv2.imdecode(buf, cv2.IMREAD_COLOR)
            assert back is not None and np.array_equal(back, img), "the WebP map must be lossless"
        else:
            ok, buf = cv2.imencode(".png", img, [cv2.IMWRITE_PNG_COMPRESSION, 9])
        assert ok
        Path(sys.argv[3]).write_bytes(buf.tobytes())
        stats["layer_map"] = {"path": sys.argv[3], "size": list(size), "bytes": len(buf), "sha256": hashlib.sha256(buf.tobytes()).hexdigest()}
    (out_dir / "layers.json").write_text(json.dumps(stats, indent=1))
    print(json.dumps(stats, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
