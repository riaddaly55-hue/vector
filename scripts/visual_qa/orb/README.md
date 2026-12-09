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
