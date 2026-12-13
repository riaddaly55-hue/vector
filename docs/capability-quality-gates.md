# Capability quality gates

**Status:** Under Review (2026-12-09). These are the gates that the new features
(`docs/new-feature-registry.md`) must pass. Thresholds marked *initial* are first proposals. They are calibrated
once, on the first real capture. **Any later change to a threshold is recorded here with its reason**; a
threshold is never loosened silently to make a result pass.

**Reporting rule for every gate:** give the command, the raw numbers and the artefacts. Words like
"pixel-perfect", "identical", "real-time on the Chromebook" or "sounds like" are used only when a gate measured
exactly that.

## C: code gates (every change; CI)

| Gate | Check | Pass |
|---|---|---|
| C-1 | `ruff check src tests` and `ruff format --check src tests` (backend) | Clean |
| C-2 | `mypy` (backend configuration) | No issues |
| C-3 | `lint-imports` | All contracts kept; the new `vector.voice` package gets its own contract |
| C-4 | `pytest` | All pass. Coverage does not fall below the previous commit's figure (89 % today). |
| C-5 | `pnpm typecheck`, `pnpm test`, `pnpm build` | Pass. The size of the home-screen bundle is reported. |
| C-6 | `python3 scripts/scan_secrets.py`; no model weights in Git (no `*.onnx`, `*.bin` or `*.safetensors`; no new file > 5 MB except owner-supplied references) | 0 findings |
| C-7 | GitHub Actions on the pushed commit | All 5 jobs green |

Changed or removed tests are listed with a reason in that day's verification doc. When the old cyan references
stop being targets, their sheet-comparison checks are retired **explicitly**: they are listed, not silently
deleted.

## V: visual gates (`scripts/visual_qa/`, deterministic fixture)

| Gate | Check | Pass (*initial*) |
|---|---|---|
| V-1 | Home screen with `?fixture=hud-idle` captured at 1671×941 against `hud-idle-1671x941.webp`, region spec `home-idle.json` | Orb-region NCC ≥ 0.88 (the art itself registers at 0.895 against this reference, which is the ceiling). Clock and date ink boxes within ±1 px; text colour ΔE ≤ 3; accent line position ±1 px and thickness ±0.5 px. Background: ≥ 95 % of pixels exactly 0 and maximum ≤ 19. Whole-frame SSIM, MAE and edge F1 are reported, not thresholded until calibrated. |
| V-2 | Orb identity at rest (motion phase 0) against the art, after uniform scaling | NCC ≥ 0.99; mean Lab ΔE ≤ 2; no rotation or mirroring (the mirrored control must score < 0.5) |
| V-3 | Nothing beneath the Orb, in every capture | Every pixel below the Orb's bounding box, outside text and panels, ≤ 19/255. No floor, pedestal, base, shadow or reflection. |
| V-4 | State matrix: 9 states × (home + every workspace) at motion phase 0 | Every Orb crop passes V-2; there is no per-state tint (ΔE between any two states ≤ 1) |

**Calibration on the first real capture (Phase C Day 1, 2026-12-10). No threshold changed.**
- **V-1 ceiling.** With the ECC registration of `scripts/visual_qa/compare_home.py`, the art registers at
  0.90053 against the reference; the Phase A estimate was 0.895. The capture reaches that ceiling.
- **Whole-frame metrics stay reported, not thresholded.** On Day 1: MAE 3.49, SSIM 0.950, edge F1 0.988. 97 % of
  the difference is the reference's redder Orb, which the owner chose not to copy.
- **V-3 has a stricter supporting check.** Outside the clock widget, |capture − art drawn by a CPU emulation of
  the renderer| must be ≤ 2 levels with WebGL. It is reported only for the `<img>` fallback, where the
  browser's own resampler draws.

**Phase C Day 1.1 (the gold interface). No threshold changed.**
- **V-2's Orb region on other views is now limited to the Orb's box.**
  - *Box:* the art's support mapped by the declared frame, plus the mask's 2 px dilation.
  - *Why:* the region is defined as "orange (R − B > 40) outside the HUD boxes". That held while the interface was cyan. Once it turned gold, the backdrop's lit arc at the dashboard's left edge, about 800 px from the Orb, counted as Orb. NCC fell to 0.653 (English) and 0.670 (Arabic), although the Orb itself had a ΔE of 0.0.
  - *Why this is not a loosening:* the box holds every pixel the renderer can draw. The home screen is measured exactly as before, and its figures are identical.
  - *Result on the dashboard:* NCC 1.0, mirrored control 0.129, residual against the emulation ≤ 1 level.

Evidence: `docs/verification/phase-c-day-1.md` and `docs/verification/phase-c-day-1.1-rebrand.md`.

## B: brand identity gates (Phase C Day 1.1; `docs/design/vector-design-system.md`)

| Gate | Check | Pass |
|---|---|---|
| B-0 | `frontend/src/test/brand.test.ts`, run inside C-5 (so CI runs it). It scans every `.css`, `.ts` and `.tsx` file of `frontend/src` except the tests. | Every colour literal is neutral (chroma < 0.03) or warm (hue 0–65° or 335–360°). There is no `hsl()` and no cool named colour. The palette constants equal `tokens.css`, every offered accent is warm, a retired accent is dropped, and `src/orb/` reads no interface token. |
| B-1 | `scripts/visual_qa/brand_qa.sh`: 44 captures of the production build. These are the idle home screen; the dashboard, the 13 workspace windows and the 5 dialogs in English and Arabic; and 5 hover states. | 0 clearly coloured pixels (brightest channel ≥ 40 and chroma ≥ 24, of 255) with a hue outside the warm band. Only pixels that the official art itself carries are exempt, where the capture gives the stage Orb's frame; they are reported as `art_exempt_px`. |
| B-2 | The same captures | The gold/amber share (hue 20–55°) of the coloured pixels. Reported, not gated. |
| B-3 | 13 key views at half size against the lossless baselines in `scripts/visual_qa/brand/baselines/` | At most 0.2 % of the pixels differ by more than 24 levels. The mean absolute difference is ≤ 1.5 levels, and ≤ 1.0 level over the baseline's coloured pixels. |

**Calibration on the first run (Phase C Day 1.1, 2026-12-10).**
- **B-1 discriminates.** The old cyan build fails on 43 of its 44 views, with 6,136 to 274,671 off-brand pixels
  each. The home screen passes because it was already orange. The new build has 0 everywhere. One home pixel
  is a pale-yellow highlight of the art (hue 65.1°) and is exempt.
- **B-3 is stable and sensitive.** A second run matches every baseline exactly (all three figures 0.0).
  - A panel moved 3 px fails (0.32 % of pixels over 24 levels).
  - Raising the green channel of the gold pixels by 8 % fails (1.357 levels over coloured pixels); 6 % passes
    (0.987).
  - The old cyan build fails on 12 of 13 views. Its home screen matches the new one exactly, which confirms
    that the rebrand left the home screen untouched.
- **Baselines belong to the capture toolchain:** the Playwright Chromium in the container, with SwiftShader.
  After an intended design change or a toolchain change, regenerate them with `--update-baselines` and look
  at every image before committing it.

Evidence: `docs/verification/phase-c-day-1.1-rebrand.md`.

## M: motion gates (the same analysis scripts, run on a captured renderer clip at the reference scale)

| Gate | Check | Pass (*initial*) |
|---|---|---|
| M-1 | Steady motion against phase A of the clip (`docs/orb-identity-and-motion-spec.md` §5.2) | Median outer-shell tangential speed per quadrant (E, S, W, N) within ±20 % or ±2 px/s; body yaw u within ±20 %; core swirl 0.5–3.5 °/s; background flow 0; camera static |
| M-2 | Burst against phase D | Peak shell speed 0.9–1.3 R/s; radius growth 7–10 %; duration 0.45–0.65 s; returns to identity (V-2) after recovery |
| M-3 | The owner watches the renderer and the reference clip side by side | Owner's written acceptance, recorded in the verification doc |
| M-4 | `prefers-reduced-motion` | The static art, with zero frame-to-frame change |

**Phase C Day 2 (the first renderer measurement). No threshold changed.**
- **Method.** The renderer is captured on a fake clock at the clip's 50/3 fps (`motion_capture.cjs`). It is
  rescaled to the clip's geometry (`scripts/visual_qa/orb/rescale.py`) and measured with the clip's own
  scripts (`analyze.py`, `analyze2.py`). `m_gates.py` applies the thresholds above.
- **M-1 fails as defined.**
  - Shell speeds E, S, W, N: 0.2, 0.3, 0.3 and 0.3 px/s against the clip's −0.4, −9.5, −19.1 and −0.6. E and N
    pass; S and W fail.
  - Body yaw: 0.07 px/s against 2.66 (fail).
  - Core swirl: 0.44°/s (fail, below 0.5).
  - Background flow and camera: static (pass).
- **M-2 fails as defined.**
  - Peak shell speed: 0.116 R/s against 0.9–1.3.
  - Radius growth: 0.63 % against 7–10 % (the clip: 8.8 %).
  - Duration: 0.12 s against 0.45–0.65 s.
- **Why.** Both gates measure texture motion. The owner's identity rules forbid moving, warping or
  re-proportioning the circuitry, and so forbid the burst's radius growth. So the renderer keeps the texture
  fixed and moves light through it.
- **Supplementary measure, reported and not a gate.** The motion report measures the light itself:
  - shell −4.08°/s against −4.03°/s designed from the clip's phase A;
  - core swirl 2.8°/s;
  - the burst's light at 0.48 R/s.
- **Not loosened or redefined.** Whether light motion is acceptable is gate M-3, the owner's side-by-side
  decision. M-4 passes: every frame under reduced motion is the exact art.
- **V-4.** It passes on the home screen and the dashboard in all 9 states (`scripts/visual_qa/state_matrix.sh`):
  - the Orb's box is pixel-identical between every pair of states;
  - V-2 and V-3 pass in all 18 captures;
  - on the dashboard, every state changes the state text.

  The 13 workspace windows were not captured separately, because their scrim covers the Orb.

Evidence: `docs/verification/phase-c-day-2-motion.md`.

**Phase C Day 2.1 (the owner's motion fidelity refinement). No threshold changed.**
- **What changed.** The renderer now moves the art's own structures by the motion measured on the clip,
  through an image-derived layer map, and returns them to the exact art. Day 2's light-only motion is gone.
  The method is the same: a capture on a fake clock at 50/3 fps, rescaled with `rescale.py`, measured with
  `analyze.py` and `analyze2.py`, and gated by `m_gates.py`.
- **M-1 passes.**
  - Shell speeds E, S, W, N: −0.4, −9.8, −16.85 and 0.5 px/s, against the clip's −0.4, −9.5, −19.1 and −0.6.
  - Body yaw: 2.515 px/s against 2.655.
  - Core swirl: 1.11°/s.
  - Background flow: 0.0475 and 0.039 px per frame (limit 0.05); the camera is static.
- **M-2 passes.**
  - Peak shell speed: 1.021 R/s (the clip: 1.175).
  - Radius growth: 7.45 % at r95 (the clip: 8.8 %). The model's growth is a uniform 8.8 %; a 16.67 fps
    capture of the 30 fps renderer never shows its peak frame.
  - Duration: 0.48 s.
  - After recovery every frame drawn at rest is identical to the first one (maximum difference 0).
- **M-3** waits for the owner's review of the side-by-side videos. **M-4** passes: under reduced motion every
  frame is the exact art.
- **Light is never counted as motion.** Both gates measure texture motion, which light alone cannot produce.
  The light budget is unchanged (ring light at most 1.14 × the art's, limit 1.20).

Evidence: `docs/verification/phase-c-day-2-1-motion-fidelity.md`.

## A: voice gates

| Gate | Check | Pass |
|---|---|---|
| A-1 | **The owner listens** to the Arabic and English samples of the selected voice and style | Owner's written acceptance. This is the only gate that decides whether a voice sounds right; no metric replaces it. |
| A-2 | Intelligibility round-trip (`scripts/voice/asr_roundtrip.py`), 2 independent runs | English WER 0 on the 3 fixed texts in both runs; Arabic mean CER ≤ 0.05 in both runs |
| A-3 | Speed and memory on the test CPU, 2 threads (`scripts/voice/bench_tts.py`) | RTF ≤ 0.35; first sentence ≤ 0.8 s; peak RSS ≤ 600 MB |
| A-4 | Behaviour tests (CI, mock adapter) | No fallback, explicit selection, hash-mismatch error, offline synthesis (`docs/voice-model-integration.md` §7) |

## P: reference-device gates (need the owner's Chromebook; they cannot be run in the cloud)

| Gate | Check | Pass (*initial*) |
|---|---|---|
| P-1 | Home screen cold start in ChromeOS Chrome; WebGL2 and WebGPU availability recorded | First Orb frame ≤ 2.0 s after navigation. Bytes of JavaScript parsed for the home screen reported. |
| P-2 | Orb frame times per tier, at the display's native resolution, for 60 s | Balanced tier: ≥ 30 fps, p95 frame time ≤ 40 ms; tab memory ≤ 300 MB. The low tier must pass if balanced does not; the default tier is chosen from these results. |
| P-3 | Voice on the device: the selected voice, both languages | RTF ≤ 0.8; first audio ≤ 1.5 s; peak RSS ≤ 700 MB with Chrome and the backend running; no swap thrashing |

Until a P gate passes on the device, the matching feature stays below M4, and all statements say
"measured on the development CPU, not on the Chromebook".

## S: security and privacy gates

| Gate | Check | Pass |
|---|---|---|
| S-1 | Microphone and camera activation | Never without an explicit user action. The indicator is visible for the whole active period, in every workspace (e2e test). Closing takes one action. |
| S-2 | Authority of voice and gestures | Cannot approve R2+ actions; an approval needs the on-screen Guardian flow (test) |
| S-3 | Camera path | The `permissions-policy` change is reviewed. Frames are never stored or uploaded (test); text in images is tainted. |
| S-4 | Biometrics | Off by default; enrolment only after consent; deletable; never the sole factor for critical administrative actions; no bystander identification |
| S-5 | Smart home | No command reaches a real device without an explicit per-device grant (test with a simulated device). No purchases. No medical claims. |
| S-6 | Voice path network | No socket opened during synthesis or recognition (socket guard test). No paid service. |
| S-7 | Audit | Voice selection, permission grants and revocations, and device grants each write a Guardian audit entry |

## D: documentation gates

| Gate | Check | Pass |
|---|---|---|
| D-1 | Feature registry | Status and evidence updated for every feature touched |
| D-2 | Verification doc per working day | Commands, raw numbers, CI run ID, changed tests with reasons, and open risks |
| D-3 | Capability registry | New IDs added when their work starts. Maturity raised only with evidence. M4 only with a P gate. |
