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

Evidence: `docs/verification/phase-c-day-1.md`.

## M: motion gates (the same analysis scripts, run on a captured renderer clip at the reference scale)

| Gate | Check | Pass (*initial*) |
|---|---|---|
| M-1 | Steady motion against phase A of the clip (`docs/orb-identity-and-motion-spec.md` §5.2) | Median outer-shell tangential speed per quadrant (E, S, W, N) within ±20 % or ±2 px/s; body yaw u within ±20 %; core swirl 0.5–3.5 °/s; background flow 0; camera static |
| M-2 | Burst against phase D | Peak shell speed 0.9–1.3 R/s; radius growth 7–10 %; duration 0.45–0.65 s; returns to identity (V-2) after recovery |
| M-3 | The owner watches the renderer and the reference clip side by side | Owner's written acceptance, recorded in the verification doc |
| M-4 | `prefers-reduced-motion` | The static art, with zero frame-to-frame change |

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
