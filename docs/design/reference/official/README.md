# Official visual references (owner-supplied, 2026-12-09)

These files define V.E.C.T.O.R.'s visual identity and supersede the cyan references in the parent
directory (`../hud-design-sheet-1536x1024.jpg`, `../hud-dashboard-1600x900.jpg`) wherever the two disagree.
They are kept in the repository because later work is measured against them. Do not edit, re-encode, crop or
recolour them. If one is replaced, record the new hash here.

| File | Original name | Role | Size | SHA-256 |
|---|---|---|---|---|
| `orb-identity-1330x1183.webp` | Glowing Golden Holographic Interface Orb(2).webp | **The Orb's permanent identity.** Every state and every workspace shows this one Orb, unaltered except for position and uniform scale. | 1330×1183, 274,140 B | `2d4495391eb8b6c35aca4f723105969c5dc146e78e6cdf46b23e7c2c1bb3e826` |
| `hud-idle-1671x941.webp` | Orange Holographic Orb HUD.webp | **The idle home screen:** the Orb, clock and date on black. It is the pixel target for the home screen. | 1671×941, 160,732 B | `0f0f4f0972a3aa0865ae46b62eb1b3588a3dff9e244f4f301891354489adcf83` |
| `orb-motion-reference-416x368.mp4` | WhatsApp Video 2026-12-09 at 9.35.30 PM.mp4 | **The motion reference.** It is analysed frame by frame and the movement is rebuilt in real time. It is never played as a substitute. Its purple room is not part of the design. | 416×368, H.264, 39 frames at 16.67 fps (2.34 s), no audio, 221,873 B | `b3d1c87a5c92a66a76e84b43da5dd3e6bd1517d984701578c01f0004cbce3f06` |

The voice candidate the owner uploaded with these references (`jarvis-high.onnx`) is **not** stored here. It
is a model weight, and it was excluded as the default voice; see `docs/voice-model-research.md`.

## Measurements

Measured on 2026-12-09; methods and full results are in `docs/orb-identity-and-motion-spec.md` and
`docs/immersive-interface-spec.md`.

| Measurement | Result |
|---|---|
| Orb in `hud-idle` against `orb-identity` | Same image: uniform scale 0.6988 × 0.6991, rotation 0.014°, ECC correlation 0.9856, NCC 0.895. The art's centre is at (835.5, 447.2); the Orb's bounding box is (535, 148)–(1141, 746). |
| Orb in video frame 1 against `orb-identity` | Same Orb: scale 0.294, rotation 0.45°, NCC 0.679 (mirrored control 0.26), blurred SSIM 0.788 |
| `hud-idle` background | 97.9 % of pixels exactly 0; maximum 19 |
| Nothing under the Orb | `hud-idle` has no pedestal, base, floor, shadow or reflection; nothing may be added |
