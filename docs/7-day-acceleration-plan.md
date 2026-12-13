# 7-day acceleration plan

**Status:** Approved by the owner on 2026-12-10, with the decisions recorded under *Owner inputs*. Proposed on
2026-12-09. **Day 1 is done:** [`verification/phase-c-day-1.md`](verification/phase-c-day-1.md). **Day 1.1 is
done:** [`verification/phase-c-day-1.1-rebrand.md`](verification/phase-c-day-1.1-rebrand.md). The owner asked for
it after reviewing Day 1: the whole interface in the V.E.C.T.O.R. identity. **Day 2 is done except the Orb zoom**
(carried forward): [`verification/phase-c-day-2-motion.md`](verification/phase-c-day-2-motion.md). The owner
asked for it as the complete motion and interaction engine.

Each day ends with:
- the gates in `docs/capability-quality-gates.md`;
- a verification doc (`docs/verification/`) with commands and raw numbers;
- a commit, a push and a green CI run;
- a short report.

Nothing is called verified on the Chromebook until a P gate has run there.

**Priorities:**
- **P0:** required for the directive's core: one Orb, no pedestal, reference motion, home screen, voice, permissions.
- **P1:** required, but may slip by a day without blocking P0.
- **P2:** design or plan only within the 7 days.

## Day 1: one Orb, the home screen, and the measuring stick (P0)

**Deliverables:**
- `scripts/visual_qa/regions/home-idle.json` and comparison extensions: Orb NCC/ΔE identity, ink boxes, accent line, background histogram, state matrix. *(F-04)*
- `frontend/src/orb/`: a raw WebGL2 renderer of the official art, at motion phase 0. Fallbacks WebGL1 → `<img>`; tiers; reduced motion. *(F-01)*
- Home view: the Orb, a live clock and date, the accent bracket and the indicator slot, on pure black. Fixture `?fixture=hud-idle`; RTL mirroring. *(F-03)*
- The dashboard moves off the home path, and the old renderer (pedestal, floor, beams, cyan and red tint) is removed from it.
- Registry: `hud.energy_core` notes updated; new IDs `hud.orb_identity` and `hud.home` added at M2.

**Gates:** V-1, V-2, V-3, C-1 to C-7.

**Status (2026-12-10): done.**
- V-1, V-2 and V-3 pass in 11 captures; the Orb is pixel-identical in all 9 states on the dashboard.
- C-1 to C-6 pass; C-7 is recorded in the verification doc.
- Moved to later days:
  - quality tiers and reduced motion go to Day 2 with the motion; there is no motion to tier yet;
  - the indicator slot goes to F-09 (Day 3).
- The fixture is the QA-only `scripts/visual_qa/fixtures/home-idle.json`, not an app parameter.

**Tests:**
- vitest: clock and date formatting in en and ar, fixture freezing, and that the renderer falls back to the same art.
- Retired cyan sheet checks are listed, with reasons.

## Day 1.1: the V.E.C.T.O.R. identity across the whole interface (P0, owner request)

The owner saw that the dashboard still used the superseded cyan theme, and asked for the whole application in
the official identity before Day 2.

**Deliverables:**
- A central design system: tokens, the `Frame` and `Wordmark` components and shared component classes
  ([`design/vector-design-system.md`](design/vector-design-system.md)).
- Every existing surface restyled in place, with its functions and data unchanged:
  - the rail, top bar, panels, command bar, dock, dialogs and chat;
  - the 13 workspace windows.
- Drawn stand-in orbs are replaced by the official art.
- Gates B-0 to B-3, 44 before and after captures, and lossless regression baselines.

**Gates:** B-0, B-1, B-3, V-1 to V-3 (thresholds unchanged; on views other than home, V-2's Orb region is now limited to the Orb's box, because the gold interface is itself orange), C-1 to C-7.

**Status (2026-12-10): done.** It does part of Day 5 early: every existing screen is already restyled. Day 5
keeps the work of promoting the screens to workspaces and wiring them.

## Day 2: the reference motion, workspaces and zoom (P0, with zoom P1)

**Deliverables:**
- **Flow-map motion** (spec §6): polar bands, shell sweep, body yaw, core swirl, gain and burst. A state-parameter table for the 9 states. *(F-02)*
- **Motion capture tool:** a Playwright clip at reference scale, analysed with the committed scripts.
- **Workspace system:** palette (`Ctrl/⌘+K`, Orb click), uniform Orb transitions, `Esc` home, one workspace at a time. *(F-05)*
- **Orb zoom** with a mip pyramid, limited at native resolution. *(F-10, P1)*

**Gates:** M-1, M-2, M-4, V-4 (states on home), C-*.

**Owner action:** watch the side-by-side comparison for M-3. This can happen any day after Day 2.

**Status (2026-12-11): done, except the Orb zoom.** The owner asked for it as the complete motion and
interaction engine ([`design/vector-motion-system.md`](design/vector-motion-system.md)).
- **Light flow instead of the §6 flow map.** The owner's rules forbid changing the Orb's shape, geometry or
  structure, so the art is never warped. Light moves through the fixed circuitry at the clip's measured flow
  speeds (shell −4.08°/s measured against −4.03°/s designed), and the bands turn by at most 2.2°.
- **States and impulses.** A state table covers the 9 states, and impulses cover the wake, a burst, a pulse and
  a dim. One motion controller drives them, together with the interface motion.
- **Wake and workspaces.** The five-stage wake, reversible window transitions and typed navigation commands.
  One workspace is open at a time; `Esc` and "go home" return to the home screen.
- **Motion capture tool** (`scripts/visual_qa/motion_capture.cjs`, `motion_report.py`) on a fake clock. Gates
  M-1 and M-2 are measured with the clip's own scripts (`scripts/visual_qa/orb/rescale.py`, `m_gates.py`).
- **Gates:**
  - M-1 and M-2 fail as defined: they measure texture motion, and here the texture is fixed by the identity
    rules.
  - M-4 passes, and V-4 passes on home and the dashboard in all 9 states.
  - M-3 waits for the owner's side-by-side review.
- **Orb zoom (F-10): not started; carried forward.**

**Day 2.1 (2026-12-11): motion fidelity refinement.** The owner did not accept Day 2's motion fidelity and
asked for the reference motion on the art's own structure before any further phase. Day 3 waits for the
owner's review of the result.
- **Structure, not light.** Six layers made from the official art's own pixels (core, inner filaments, internal
  circles, middle rings, outer ribs, particles) move by fields fitted to the clip's optical flow. The burst
  whips the outer ribs counter-clockwise on the lower left, with the clip's smear and 8.8 % uniform growth.
  Every cycle and every burst returns to the exact art. No geometry is generated.
- **Gates.** M-1 and M-2 pass with the clip's own scripts, with no threshold changed. M-4 passes. M-3 waits for
  the owner's review of the side-by-side videos. The motion report shows 0 failed checks on 17 captures.
- **Performance.** On the same tier the Orb draws in about half Day 2's time under SwiftShader. A slower wake
  under a 4× CPU throttle was found and fixed (the burst's inverse and smear now do only the work they need).
- Evidence: [`verification/phase-c-day-2-1-motion-fidelity.md`](verification/phase-c-day-2-1-motion-fidelity.md).

## Day 3: voice output and the permission framework (P0)

**Deliverables:**
- **Permissions and indicators:** a sensor-permission model with Guardian audit, and indicators beside the clock that no workspace can hide. *(F-09)*
- **`vector.voice`:**
  - the `SpeechSynthesizer` port;
  - a Supertonic adapter (ONNX Runtime, pinned) and a mock adapter;
  - lazy load and idle unload, plus the memory admission check;
  - hash verification against the lock file;
  - explicit selection, audited;
  - no fallback.

  *(F-07)*
- `/ws/voice` streaming of sentence PCM; HUD `VoicePlayer` (Web Audio) with barge-in stop; the Orb's "responding" intensity follows the output level.
- Settings ▸ Voice: installed voices, licence, source and revision, sample, and "Use this voice".

**Gates:** A-2, A-3, A-4, S-6, S-7, C-*.

**Owner decision (2026-12-10):** Supertonic 3, M3, for Arabic and English. `supertonic3-M3-en.wav` is the approved
reference, and the real model must synthesise. The voice stays inactive until the integration is technically
verified (A-2 to A-4). A-1 is the owner's listening check of M3 synthesised by the integration; it is not a choice
between alternatives.

## Day 4: speech input (P0)

**Deliverables:**
- Push-to-talk microphone behind the indicator, with Silero VAD and local STT. Measure faster-whisper small and base on the development CPU, then pick by gate.
- Transcripts flow into the existing chat; voice commands open workspaces; barge-in. *(F-08)*

**Gates:** S-1, S-2, S-6, C-*.

## Day 5: workspaces, part 1, restyled (P1)

**Deliverables:** Research, Task Execution, Guardian (approvals and audit chain), Memory, Multi-Agent, System
Status and Settings, in the orange-on-black language, wired to the existing APIs. Voice workspace (transcript,
mic, voice choice). *(F-06)*

*Day 1.1 restyled every existing screen in this language already ([design system](design/vector-design-system.md)).
Day 5 builds on those components.*

**Gates:** V-4 (every workspace), keyboard e2e, C-*.

## Day 6: workspaces, part 2, new UIs over existing engines (P1)

**Deliverables:**
- Scientific Computing, Simulation, Engineering (with a geometry preview that lazy-loads three.js, pinned exactly), Programming and Discovery.
- Smart Home, Vision & Camera and Productivity are listed as "planned" in the palette. *(F-06)*

**Gates:** V-4, C-*; the bundle-size report shows three.js only in 3D workspace chunks.

## Day 7: device validation, hardening and the P2 designs

**Deliverables:**
- `scripts/device/`, the Chromebook harness *(F-18)*. **The owner runs it on the reference Chromebook**, with the agent's help over Remote Control if available. Tiers and voice settings are tuned from the results.
- Accessibility pass (focus, labels, contrast) and RTL pass.
- P2 design documents:
  - Smart Home (Matter, local-first, authorisation model) *(F-12)*;
  - mobile-companion ADR draft *(F-14)*;
  - registry entries at M1.
- Final verification doc and report.

**Gates:** P-1, P-2, P-3 (if the device is available), all C, V, M and S gates.

## What is explicitly not in the 7 days

- Wake word (F-11) and gestures (F-16).
- Vision and camera implementation (F-13).
- Biometrics (F-17): blocked by the secrets vault.
- Productivity backend (F-15): blocked by the job queue.
- Mobile-companion code (F-14): needs an ADR first.
- Smart Home device control (F-12).

## Owner inputs that unblock the plan

| Input | Needed by | Default if not given |
|---|---|---|
| Approve this plan and its priorities | Day 1 | **Approved (2026-12-10)** |
| Orb colour: the art unmodified, or the HUD's slightly redder grade (spec §2) | Day 1 | **Decided: the art, unmodified.** No state-based or alert colour. |
| Motion approach: bounded flow map that always returns to the exact art (spec §6) | Day 2 | **Decided: the MP4 is the motion reference.** Fixed camera; swirl, body rotation, outer movement, acceleration and burst preserved; no added geometry or distortion; uniform scaling only; smooth return to baseline. |
| Listen to the voice samples and choose: Supertonic M3 (default), M5 (deeper), or Kokoro British English | Day 3 | **Decided: Supertonic 3, M3, for Arabic and English** (`supertonic3-M3-en.wav` is the approved reference). The real model must synthesise; the voice stays inactive until the integration is technically verified. No alternative is offered or used as a fallback. |
| Arabic clock digits: Latin (as in the reference) or Arabic-Indic | Day 1 | **Decided: Latin** |
| Access to the reference Chromebook for P gates | Day 7 | P gates stay open; nothing is called Chromebook-verified |
| A higher-resolution master of the Orb (optional) | Day 2 | Zoom limited to the current art's native resolution |

## Risks

| # | Risk | Likelihood / impact | Mitigation |
|---|---|---|---|
| R-1 | Voice too slow on the Celeron: unmeasured; expected 2–4× slower than the test CPU | Medium / High | Fewer flow steps, int8 quantisation (re-validated), or the owner explicitly choosing Piper (option C). Never a silent switch. |
| R-2 | Owner does not like any tested voice (I cannot listen) | Medium / Medium | Three engines and 12 voices staged; the selection UI makes switching explicit and cheap |
| R-3 | Motion fidelity against identity: the clip morphs details that the art does not contain | High / Medium | Bounded flow map plus the owner's side-by-side review (M-3). *Day 2: it occurred. The renderer moves light, not texture, so M-1 and M-2 fail as defined, and M-3 decides.* *Day 2.1: the art's own layers move by the clip's measured motion; M-1 and M-2 pass, and M-3 decides.* |
| R-4 | 4 GB RAM: Chrome, backend, TTS (≈ 0.5 GB) and STT (≈ 0.5 GB) | Medium / High | Lazy load and idle unload, admission check, one model active at a time, measured on the device |
| R-5 | 13 workspaces in 2 days is ambitious | Medium / Medium | Restyling reuses existing screens; new UIs start read-only over existing APIs; slippage goes to P2 and is reported |
| R-6 | Supertonic upstream is archived; OpenRAIL-M restrictions | Low / Medium | Pinned hashes, in-house pre- and post-processing, restrictions mapped to controls |
| R-7 | Retiring the cyan references breaks existing visual-QA checks | High / Low | Checks are retired explicitly, listed in the verification doc, and replaced by the V gates |
| R-8 | GPL components if option B or C is chosen and V.E.C.T.O.R. is ever distributed | Low / Medium | Process isolation; the owner decides the licence |
| R-9 | New sensor surfaces (mic, camera) widen the privacy and security exposure | Medium / High | F-09 first; S gates; Guardian audit; camera policy change reviewed separately |
| R-10 | No access to the reference Chromebook within the 7 days | Medium / High | Everything is reported as "development CPU" until P gates run; nothing is promoted to M4 |
