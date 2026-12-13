# Orb reference analysis

Analysis tools behind `docs/orb-identity-and-motion-spec.md`. They are not product code and not part of CI.
They need a separate virtualenv with `opencv-python-headless==5.1.0`, `numpy==2.5.5` and
`scikit-image==0.26.0` (the versions used on 2026-12-09), plus `ffmpeg`.

```bash
REF=docs/design/reference/official
mkdir -p /tmp/orb/frames
ffmpeg -v error -i $REF/orb-motion-reference-416x368.mp4 -fps_mode passthrough /tmp/orb/frames/f%03d.png
python -I scripts/visual_qa/orb/analyze.py  /tmp/orb/frames /tmp/orb/motion.json
python -I scripts/visual_qa/orb/analyze2.py /tmp/orb/frames /tmp/orb/motion.json /tmp/orb/motion2.json
python -I scripts/visual_qa/orb/identity.py $REF/orb-identity-1330x1183.webp /tmp/orb/frames/f001.png /tmp/orb/motion.json /tmp/orb
python -I scripts/visual_qa/orb/hud_geom.py $REF/orb-identity-1330x1183.webp $REF/hud-idle-1671x941.webp /tmp/orb
```

The extraction produces 39 frames. Re-running `analyze.py` and `analyze2.py` on them reproduced the committed
`orb-motion-measurements.json` exactly: `motion_summary`, `motion_frames` and `flow_frames` were byte-for-byte
the same values, checked on 2026-12-09. The same scripts are used to measure the renderer: capture a clip at
the reference scale and apply gates M-1 and M-2 (`docs/capability-quality-gates.md`).

## Gates M-1 and M-2 on the renderer

`rescale.py` brings a renderer capture to the clip's geometry (the r95 and centroid of clip frame 1, one
transform for every frame), and `m_gates.py` applies the thresholds of
`docs/capability-quality-gates.md` to the outputs of `analyze.py` and `analyze2.py`. Captures come from
`scripts/visual_qa/motion_capture.cjs` at the clip's frame rate. Run these commands from the repository root:

```bash
REF=docs/design/reference/official/orb-motion-measurements.json
node scripts/visual_qa/motion_capture.cjs /tmp/orb/r-idle --sequence idle --fps 16.666666666666668 --seconds 6
node scripts/visual_qa/motion_capture.cjs /tmp/orb/r-states --sequence states --fps 16.666666666666668
python -I scripts/visual_qa/orb/rescale.py /tmp/orb/r-idle /tmp/orb/idle $REF 40 39
python -I scripts/visual_qa/orb/analyze.py  /tmp/orb/idle /tmp/orb/idle.json
python -I scripts/visual_qa/orb/analyze2.py /tmp/orb/idle /tmp/orb/idle.json /tmp/orb/idle2.json
# the alert burst starts at frame index 117 of the states capture; start 3 frames earlier, same transform
python -I scripts/visual_qa/orb/rescale.py /tmp/orb/r-states /tmp/orb/burst $REF 114 39 790.19,425.28,280.98
python -I scripts/visual_qa/orb/analyze.py  /tmp/orb/burst /tmp/orb/burst.json
python -I scripts/visual_qa/orb/analyze2.py /tmp/orb/burst /tmp/orb/burst.json /tmp/orb/burst2.json
python -I scripts/visual_qa/orb/m_gates.py $REF /tmp/orb/idle.json /tmp/orb/idle2.json /tmp/orb/burst.json /tmp/orb/burst2.json 3
```

The transform `790.19,425.28,280.98` is the Orb's centroid and r95 in the 1600×900 capture, measured on the
idle capture's frame 40, a rest frame (it is printed by the first `rescale.py`). The optical-flow scripts
measure texture. Since Day 2.1 the renderer moves the art's own structure, so they see its motion as they see
the clip's; light alone would be invisible to them.

## Layers, fitted fields and the burst (Day 2.1)

These tools decompose the art into image-derived layers, fit the clip's motion per layer and measure the
burst structure by structure. `docs/verification/phase-c-day-2-1-motion-fidelity.md` gives every result.

```bash
ART=docs/design/reference/official/orb-identity-1330x1183.webp
# the layers (core, filaments, internal circles, rings, ribs, particles) as masks from the art's own pixels;
# the third argument writes the renderer's layer map (frontend/src/orb/assets)
python -I scripts/visual_qa/orb/layers.py $ART /tmp/orb/layers
# the two motion fields (inner body, shell) fitted to the clip's optical flow
python -I scripts/visual_qa/orb/fit_motion.py /tmp/orb/frames /tmp/orb/layers/layers.npz /tmp/orb/fit.json
# per-layer motion: the clip, then a rescaled capture (idle frames 2-29; the burst: clip 30-39, capture 4-13)
python -I scripts/visual_qa/orb/measure_layers.py /tmp/orb/frames /tmp/orb/layers/layers.npz /tmp/orb/clip-layers.json clip 2 29
python -I scripts/visual_qa/orb/measure_layers.py /tmp/orb/idle /tmp/orb/layers/layers.npz /tmp/orb/idle-layers.json render 2 29
# the outer ribs' turn per 30-degree sector, frame to frame (steps on the search limit are reported and left
# out); for a capture, its frames.json and the capture index of frame 1 undo the uniform growth
python -I scripts/visual_qa/orb/burst_sectors.py /tmp/orb/frames 29 39 /tmp/orb/clip-sectors.json
python -I scripts/visual_qa/orb/burst_sectors.py /tmp/orb/burst 3 13 /tmp/orb/burst-sectors.json /tmp/orb/r-states/frames.json 114
# how far each sequence departs from its own first frame (silhouette IoU, NCC, bottom excursion, limb turn)
python -I scripts/visual_qa/orb/identity_envelope.py /tmp/orb/frames /tmp/orb/idle /tmp/orb/identity.json
```
