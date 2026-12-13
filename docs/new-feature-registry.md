# New feature registry (directive of 2026-12-09)

Every feature the directive introduces, plus a few proposals, recorded with the fields the directive requires.

**Statuses:** Proposed → Under Review → Approved → Planned → Implemented → Verified; or Deferred / Rejected.
**Planned** means the owner's directive requires the feature and it is scheduled in
`docs/7-day-acceleration-plan.md`; work starts only after the owner reviews the plan. **Verified** needs the
gates in `docs/capability-quality-gates.md`, including the reference Chromebook where a gate requires it.

Existing capability IDs refer to `backend/src/vector/config/capabilities.yaml`. New IDs (marked *new*) are
added to the registry when their work starts, at M1 and then M2. They are not added before, so that the
registry keeps recording only what is built or approved for design.

**Cost** is the monetary cost to the owner (always €0: no paid service, API or subscription), then the
estimated build effort.

## Summary

| ID | Feature | Priority | Status | Plan day |
|---|---|---|---|---|
| F-01 | Orb identity renderer (one Orb, no pedestal) | P0 | Implemented (Day 1) | 1 |
| F-02 | Reference motion reconstruction | P0 | Implemented (Day 2, refined on Day 2.1): M-1 and M-2 pass; M-3 pending | 2 |
| F-03 | Idle home screen (Orb, clock, date) | P0 | Implemented (Day 1) | 1 |
| F-04 | Screenshot comparison pipeline for the new interface | P0 | Implemented (Day 1) | 1 |
| F-05 | Workspace system (hidden by default, available on demand) | P0 | Implemented (Day 2) | 2 |
| F-06 | The 16 workspaces | P1 | Planned (13 of 16 in 7 days); 3 Deferred | 5–6 |
| F-07 | Voice output (free local TTS, explicit selection, no fallback) | P0 | Implemented (Day 3): Supertonic 3 M3; A-1 pending, A-2 failed 1 of 2 runs | 3 |
| F-08 | Speech input (local STT, push-to-talk, mic indicator) | P0 | Implemented (Day 3): Egyptian accuracy weak | 3 |
| F-09 | Permission and activity-indicator framework | P0 | Partial (Day 3): microphone only | 3 |
| F-10 | Orb zoom with progressive detail | P1 | Planned; not started on Day 2, carried forward | 2 → later |
| F-11 | Wake word | P2 | Implemented (Day 3) inside an owner-started mic session; no always-on listening | 3 |
| F-12 | Smart Home (local-first, Matter) | P2 | Under Review (design only in 7 days) | 7 |
| F-13 | Vision & Camera workspace | P2 | Under Review | — |
| F-14 | Mobile companion | P2 | Proposed (plan only) | 7 |
| F-15 | Productivity and Lifestyle | P2 | Proposed | — |
| F-16 | Gesture control | P2 | Deferred | — |
| F-17 | Opt-in biometrics (second factor only) | P2 | Proposed | — |
| F-18 | Chromebook validation harness | P0 | Planned; P-1/P-2 harness prepared on Day 1, not yet run on the device | 7 |
| F-19 | Film-character voice clone (`jarvis-high.onnx`) | — | **Rejected** | — |
| F-20 | Orb as ambient status (motion encodes system activity) | P2 | Proposed; the mapping exists in the motion controller (Day 2), most events not yet reported | — |
| F-21 | V.E.C.T.O.R. interface identity across the whole application (owner request) | P0 | Implemented (Day 1.1) | 1.1 |

---

### F-01 Orb identity renderer
- **Description:** Render the official art `orb-identity-1330x1183.webp` as the one Orb with raw WebGL2. Fallbacks are WebGL1 and then a static image; every path shows the same Orb. Nothing is drawn beneath it. It replaces the procedural cyan orb, the pedestal, the floor and the per-state tint.
- **Objective:** One permanent visual identity in every state and workspace.
- **Capabilities:** `hud.energy_core` (re-scoped; its M3 refers to the superseded design); *new* `hud.orb_identity`.
- **Dependencies:** The official art (in the repository), and `docs/orb-identity-and-motion-spec.md` I-1 to I-7.
- **Architecture impact:** A new `frontend/src/orb/` module. Three.js leaves the home screen (lazy-loaded only by 3D workspaces). The old `components/core/*` is retired after review. *Day 1:* `components/core/*` and its dev pages are deleted, and no chunk contains three.js.
- **Privacy and security:** None. It is a static asset with no network access.
- **Hardware:** Expected to cost less than the current scene; must be measured on the Celeron (P-1, P-2).
- **Cost:** €0; about 0.5 day.
- **Acceptance criteria:** V-2, V-3, V-4; C-1 to C-7.
- **Status:** Implemented (Day 1).
  - V-2 and V-3 pass in 11 captures and in the 9-state dashboard matrix.
  - The dashboard part of V-4 passes: the Orb is pixel-identical in all 9 states. The full V-4 comes with the motion on Day 2.
  - *Day 2:* V-4 passes on the home screen and the dashboard in all 9 states at motion phase 0 (`scripts/visual_qa/state_matrix.sh`). The workspace windows cover the Orb with their scrim, so their part was not measured separately. Evidence: `docs/verification/phase-c-day-2-motion.md`.
  - P-1 and P-2 are not yet measured on the Chromebook.
  - Evidence: `docs/verification/phase-c-day-1.md`.

### F-02 Reference motion reconstruction
- **Description:** Real-time, image-based animation of the art: a bounded flow map in polar bands, core swirl, body yaw, outer-shell sweep, brightness variation and an event burst. Parameters come from the frame-by-frame analysis. It does not invent an interior.
- **Objective:** Exact reference motion within the measured tolerances, without changing identity.
- **Capabilities:** *new* `hud.orb_motion`.
- **Dependencies:** F-01; spec §5–§6.
- **Architecture impact:** One shader and a parameter table. Voice and events modulate only intensity and timing.
- **Privacy and security:** None.
- **Hardware:** About 6 texture fetches per pixel inside the Orb box; must be measured on the device (P-2).
- **Cost:** €0; about 1 day.
- **Acceptance criteria:** M-1, M-2, M-3 (owner side-by-side); V-2 at motion phase 0.
- **Status:** Implemented (Day 2, refined on Day 2.1). **M-1 and M-2 pass; M-3 is pending.**
  - *Day 2* moved light through the fixed circuitry, so M-1 and M-2 failed as defined. The owner did not accept
    that fidelity and asked for the clip's motion on the art's own structure (Day 2.1).
  - *Day 2.1.* Six image-derived layers of the official art, and fields fitted to the clip's optical flow, move
    the existing structure: the shell turns counter-clockwise on the left limb and the inner body swirls and
    drifts. The burst whips the outer ribs on the lower left with 8.8 % uniform growth. Every cycle and burst
    returns to the exact art. No geometry is generated.
  - M-1: shell speeds −0.4, −9.8, −16.85 and 0.5 px/s against the clip's −0.4, −9.5, −19.1 and −0.6. M-2: peak
    1.021 R/s, growth 7.45 % at r95, duration 0.48 s.
  - M-3 is pending the owner's side-by-side review. M-4 passes: under reduced motion every frame is the exact art.
  - The return after the burst is designed (the clip ends mid-burst), and the breathing period is still an
    assumption.
  - Evidence: `docs/verification/phase-c-day-2-1-motion-fidelity.md` (Day 2: `phase-c-day-2-motion.md`);
    design: `docs/design/vector-motion-system.md`.

### F-03 Idle home screen
- **Description:** Only the Orb, a live clock and a date on pure black, with the reference's accent bracket. It has a fixed fixture (21:47:36, Thu, Dec 10, 2026) for pixel tests, and AR/RTL mirroring.
- **Objective:** The idle interface the owner specified.
- **Capabilities:** `hud.shell` (re-scoped), `hud.i18n`; *new* `hud.home` (added on Day 1 at M2).
- **Dependencies:** F-01, F-04.
- **Architecture impact:** `Shell.tsx` becomes the on-demand dashboard; the home route is a new minimal view.
- **Privacy and security:** Activity indicators sit beside the clock (F-09).
- **Hardware:** Negligible.
- **Cost:** €0; about 0.5 day.
- **Acceptance criteria:** V-1, V-3; vitest for clock and date formatting in en and ar.
- **Status:** Implemented (Day 1).
  - V-1 passes at 1671×941: ink boxes within ±1 px; text ΔE ≤ 0.8; accent line within 0.21 px; background 99.94 % exactly black.
  - The fixture is QA-only (`scripts/visual_qa/fixtures/home-idle.json`), injected by Playwright.
  - The indicator slot comes with F-09.

### F-04 Screenshot comparison pipeline
- **Description:** A region spec `home-idle.json`, Orb identity metrics (NCC, ΔE), ink-box metrics for the text, accent-line metrics, a background histogram, and a state-matrix capture. It reuses `compare.py`, `shot.cjs` and `canonical.cjs`.
- **Objective:** Evidence instead of claims ("no pixel-perfect without evidence").
- **Capabilities:** QA tooling (not a product capability).
- **Dependencies:** Playwright Chromium (pre-installed in CI images and here).
- **Architecture impact:** `scripts/visual_qa/` only.
- **Privacy and security:** None.
- **Hardware:** CI or the development machine.
- **Cost:** €0; about 0.5 day.
- **Acceptance criteria:** Reports produced on every UI change; thresholds in V-1 to V-4.
- **Status:** Implemented (Day 1).
  - `canonical.cjs --view home`, `compare_home.py`, `home_qa.sh` (11 captures) and `regions/home-idle.json`.
  - The cyan checks of `compare.py` and `sheet_compare.py` are retired explicitly (`"retired"` in their region specs).
  - *Day 1.1:* every remaining cyan check is retired. The brand gates B-0 to B-3 (`brand.test.ts`, `brand_qa.sh`, `brand_check.py`) measure the new identity; see F-21.

### F-05 Workspace system
- **Description:** A command palette (`Ctrl/⌘+K`, Orb click, voice), one open workspace at a time, the Orb moved and scaled uniformly, `Esc` to return home, and reduced motion.
- **Objective:** Hidden by default, available on demand.
- **Capabilities:** `hud.shell`; *new* `hud.workspaces`.
- **Dependencies:** F-01, F-03.
- **Architecture impact:** It replaces the always-on dashboard and reuses `ScreenHost` for content.
- **Privacy and security:** Workspaces cannot hide the activity indicators.
- **Hardware:** One workspace mounted at a time.
- **Cost:** €0; about 0.5 day.
- **Acceptance criteria:** Keyboard-only navigation e2e; V-4 (the same Orb in every workspace).
- **Status:** Implemented (Day 2).
  - The workspaces open on request: `Ctrl/⌘+K`, an Orb click, or a typed command such as "Vector, open Research" in English or Arabic. There is no voice yet.
  - Every step is part of the five-stage wake and reversible window transitions. One window is open at a time. `Esc` or "go home" returns to the minimal home screen.
  - Keyboard paths are covered by `app.test.tsx` and `chat.test.tsx`; there is no browser e2e for them. V-4 passes on the home screen and the dashboard.
  - Evidence: `docs/verification/phase-c-day-2-motion.md`.

### F-06 The 16 workspaces
- **Description:** Voice, Research, Task Execution, Guardian, Memory, Multi-Agent, Scientific Computing, Simulation, Engineering, Programming, Discovery, Smart Home, System Status, Vision & Camera, Productivity, Settings (`docs/immersive-interface-spec.md` §2.2).
- **Objective:** On-demand access to every capability, in one visual language.
- **Capabilities:** The existing engines (M2 and M3) listed per workspace.
- **Dependencies:** F-05, and the backend APIs that already exist for 11 of them.
- **Architecture impact:** Seven existing screens are restyled and wired; new UIs are built over the existing REST APIs; 3D views lazy-load three.js.
- **Privacy and security:** The Guardian workspace surfaces approvals and the audit log. Vision, Smart Home and Voice follow F-09.
- **Hardware:** One workspace at a time.
- **Cost:** €0; about 2 days for 13 workspaces.
- **Acceptance criteria:** Each workspace has a vitest render test with real API fixtures, shows the same Orb (V-4), and passes keyboard navigation.
- **Status:** Planned for 13 (Voice, Research, Task Execution, Guardian, Memory, Multi-Agent, Scientific Computing, Simulation, Engineering, Programming, Discovery, System Status, Settings). **Deferred:** Smart Home, Vision & Camera and Productivity, which need new backends (F-12, F-13, F-15). They appear in the palette as "planned".

### F-07 Voice output
- **Description:** Local TTS through `vector.voice`. The provisional default is Supertonic 3, style M3, for Arabic and English. Selection is explicit, there is no fallback, sentences stream, playback can be interrupted (barge-in), and output level drives the Orb.
- **Objective:** A free voice inspired by JARVIS's role, not a clone; replaceable only by the owner's explicit choice.
- **Capabilities:** `voice.layer` (M1 → M2).
- **Dependencies:** `onnxruntime` (new backend dependency; pinned, wheel size checked); the staged models (`scripts/voice/`).
- **Architecture impact:** A new backend package and `/ws/voice`; a Settings ▸ Voice page.
- **Privacy and security:** No network at synthesis time, Guardian audit of voice selection, the OpenRAIL-M restrictions mapped (voice research §6), and no cloning input.
- **Hardware:** About 490–560 MB RSS while loaded (lazy load, idle unload). RTF 0.2 on the test CPU; the Celeron is unmeasured (P-3).
- **Cost:** €0; about 1 day.
- **Acceptance criteria:** A-1 to A-4; S-6, S-7.
- **Status:** Implemented (Phase C Day 3). Supertonic 3 M3 is the production voice, streamed sentence by sentence (first audio 0.6 s, RTF 0.22–0.25, about 500 MB). A-3 and A-4 pass; A-2 passed in run 1 and failed in run 2 (one English word blurred); A-1, the owner's listening, is pending. M3 speaks Arabic as written, with no Egyptian accent. Evidence: `docs/verification/phase-c-day-3-voice.md`.

### F-08 Speech input
- **Description:** Push-to-talk microphone (an explicit gesture), Silero VAD and local STT. The candidate is faster-whisper small int8, or base if the Celeron requires it. Transcripts go into the existing chat pipeline. Voice commands open workspaces.
- **Objective:** Natural voice interaction in Arabic and English.
- **Capabilities:** `voice.layer`, `voice.conversation` (M1 → M2).
- **Dependencies:** F-09, F-07 (for barge-in).
- **Architecture impact:** Audio capture in the browser and STT in the backend worker.
- **Privacy and security:** The mic opens only on explicit action, behind a persistent indicator. Recordings are not stored and there is no cloud. Voice cannot approve anything above R1.
- **Hardware:** STT RAM and CPU on the Celeron are unmeasured. faster-whisper small is 486 MB on disk; base is the fallback the owner may choose.
- **Cost:** €0; about 1 day.
- **Acceptance criteria:** S-1, S-2; a WER test on recorded fixtures (synthetic TTS audio in CI with the mock); latency on the test CPU.
- **Status:** Implemented (Phase C Day 3). faster-whisper small with VAD endpointing, partials and barge-in; transcripts go through `core.handle`. WER: English 0.064, MSA 0.25, Egyptian 0.62 (0.41 with the optional large-v3-turbo). The mic is click-to-toggle rather than push-to-talk. Evidence: `docs/verification/phase-c-day-3-voice.md`.

### F-09 Permission and activity-indicator framework
- **Description:** A single client and server model of sensor permissions (mic, camera, devices): grant, revoke and expiry, with indicators beside the clock that no workspace can hide. Guardian audits every grant.
- **Objective:** "Never silently activate a camera or microphone."
- **Capabilities:** `guardian.policy`, `guardian.audit` (extended).
- **Dependencies:** None.
- **Architecture impact:** A small permissions store and a HUD indicator component.
- **Privacy and security:** This feature is the control itself.
- **Hardware:** None.
- **Cost:** €0; about 0.5 day.
- **Acceptance criteria:** S-1, S-3, S-7.
- **Status:** Partial (Phase C Day 3). The microphone has explicit consent, a lit indicator for the whole live period, mute and stop, and Guardian audit entries for consent, mic and wake-mode changes. There is no general sensor store yet (no camera exists), and grants do not expire.

### F-10 Orb zoom with progressive detail
- **Description:** Zoom into the art through a mip pyramid, up to its native resolution. Beyond that, either stop or show a "maximum detail" indicator; never generative upscaling.
- **Objective:** Real detail on demand, honestly limited.
- **Capabilities:** *new* `hud.orb_zoom`.
- **Dependencies:** F-01. A higher-resolution master from the owner is optional.
- **Architecture impact:** The texture pyramid and a zoom gesture or wheel.
- **Privacy and security:** None.
- **Hardware:** One texture (≈ 7 MB of GPU memory with mipmaps).
- **Cost:** €0; about 0.25 day.
- **Acceptance criteria:** No upscaling beyond native without the indicator; I-6.
- **Status:** Planned. It was planned for Day 2 but not started; carried forward.

### F-11 Wake word
- **Description:** Local wake-word detection (openWakeWord candidate), off by default.
- **Objective:** Hands-free activation.
- **Capabilities:** `voice.layer`.
- **Dependencies:** F-08, and a licence check of the wake-word models.
- **Architecture impact:** An always-listening local loop **while enabled**.
- **Privacy and security:** Highest privacy sensitivity. Opt-in, with a permanent indicator while armed, and audio is never stored.
- **Hardware:** Continuous CPU use on the Celeron; must be measured.
- **Cost:** €0; about 1 day.
- **Acceptance criteria:** False-accept and false-reject rates measured; S-1.
- **Status:** Implemented (Phase C Day 3) in a privacy-first form. Configurable phrases are spotted locally by Whisper base, only while the owner has the mic on (no background listening); openWakeWord was rejected for its non-commercial model licence. 42/45 English and 23/25 Arabic synthetic positives, 0 false wakes in 61 min of human speech. Evidence: `docs/verification/phase-c-day-3-voice.md`.

### F-12 Smart Home (local-first, Matter)
- **Description:** A device registry and control through a local Matter controller. Candidates such as python-matter-server, Home Assistant or a Matter SDK need licence and footprint checks. Simulated devices come first.
- **Objective:** Home control without cloud dependence.
- **Capabilities:** *new* `integrations.smart_home` (under `integrations.adapters`).
- **Dependencies:** F-09, Guardian approvals, and a Matter controller on the owner's network.
- **Architecture impact:** An adapter behind a port, and a device-state model.
- **Privacy and security:** **No real device control without explicit per-device authorisation.** No automatic purchases. Actions above R1 need Guardian approval. No medical claims about environment or health data.
- **Hardware:** A Matter or Thread border router may be needed; not owned or verified.
- **Cost:** €0 software; any hardware is the owner's decision.
- **Acceptance criteria:** Simulated-device tests; an authorisation test proving no command goes to a real device without a grant.
- **Status:** Under Review. The 7-day plan delivers only the design and registry entries.

### F-13 Vision & Camera workspace
- **Description:** On-demand camera frames processed in the browser or locally (OCR, scene description through the existing vision tool plan).
- **Objective:** Visual input on demand.
- **Capabilities:** `tools.vision`, `perception.vision_advanced` (M1; M2 since Day 5).
- **Dependencies:** F-09, and a reviewed change of `permissions-policy` (`camera=()` today). *Day 5: changed to `camera=(self)` in ADR-0026; capabilities now M2. See `docs/verification/phase-c-day-5-spatial.md`.*
- **Architecture impact:** A browser capture path; text found in images is tainted as untrusted.
- **Privacy and security:** Consent, an indicator, frames never stored, no identification of bystanders.
- **Hardware:** Webcam; CPU for local detection unmeasured.
- **Cost:** €0; about 1–2 days.
- **Acceptance criteria:** S-1, S-3; taint tests.
- **Status:** Implemented (Phase C Day 5), partly verified: recorded images through a fake camera device, not a physical camera; see `docs/verification/phase-c-day-5-spatial.md`.

### F-14 Mobile companion
- **Description:** A phone client on the local network: an installable PWA served by the backend, which pairs with a one-time code and shows notifications, approvals and voice push-to-talk.
- **Objective:** Reach V.E.C.T.O.R. away from the Chromebook while it stays local-first.
- **Capabilities:** `platform.cross` (M1).
- **Dependencies:** Pairing and auth extension of `guardian.api_auth`. The loopback-only binding must change, which is a security decision.
- **Architecture impact:** LAN exposure is a significant change and needs its own ADR.
- **Privacy and security:** Device pairing, per-device tokens, approvals still on-screen, TLS on the LAN.
- **Hardware:** The owner's phone.
- **Cost:** €0; several days.
- **Acceptance criteria:** An ADR approved by the owner before any code.
- **Status:** Proposed (plan only).

### F-15 Productivity and Lifestyle
- **Description:** Calendar, notes, reminders and routines, local-first and without medical advice.
- **Objective:** Daily usefulness.
- **Capabilities:** `proactive.engine` (M1); *new* `productivity.*`.
- **Dependencies:** `memory.short_long`, `kernel.queue` (reminders need a scheduler).
- **Architecture impact:** A new package and a scheduler.
- **Privacy and security:** Personal data stays local, under user control.
- **Hardware:** Minimal.
- **Cost:** €0; several days.
- **Acceptance criteria:** Defined when it moves to Under Review.
- **Status:** Proposed.

### F-16 Gesture control
- **Description:** In-browser hand tracking for navigation only.
- **Objective:** Touchless navigation.
- **Capabilities:** `interaction.gestures` (M1; M2 since Day 5).
- **Dependencies:** F-13 (camera), F-09.
- **Architecture impact:** A WASM hand-tracking model in the browser.
- **Privacy and security:** Gestures never authorise. They are limited to R0–R1 UI actions, and frames are never stored.
- **Hardware:** About 15–25 FPS expected on the Celeron (registry note), unmeasured.
- **Cost:** €0; about 1–2 days.
- **Acceptance criteria:** S-2; false-trigger rate measured.
- **Status:** Implemented as a prototype (Phase C Day 5): five poses and swipes, temporal confirmation, off/armed/active modes and an allow-list of safe UI actions; measured on HaGRID stills and recorded footage only.

### F-17 Opt-in biometrics
- **Description:** Optional speaker or face verification as a **second factor** for convenience actions.
- **Objective:** Convenience without weakening Guardian.
- **Capabilities:** *new* `guardian.biometric_factor`.
- **Dependencies:** F-08 or F-13.
- **Architecture impact:** Templates encrypted at rest; needs `guardian.secrets` (M1) first.
- **Privacy and security:** Off by default, enrolment only with consent, deletable, **never the sole factor for critical administrative actions**, and never used on bystanders.
- **Hardware:** Unmeasured.
- **Cost:** €0.
- **Acceptance criteria:** S-4.
- **Status:** Proposed. It is blocked by the secrets vault.

### F-18 Chromebook validation harness
- **Description:** Scripts that measure, on the reference device: home-screen startup, Orb FPS and frame-time percentiles per tier, tab memory, voice RTF, time to first audio, and RSS. Results are committed as evidence.
- **Objective:** Turn "expected" into measured; it is the only route to M4.
- **Capabilities:** `kernel.hardware`.
- **Dependencies:** **The owner's Chromebook**; this cannot be done in the cloud container.
- **Architecture impact:** `scripts/device/`, plus a probe in the HUD (`frontend/src/device/`).
  - The probe is a lazy chunk that loads only with `?bench=p1` or `?bench=p2`, after the first Orb frame.
  - It must run in ChromeOS Chrome to measure the real browser.
- **Privacy and security:** Local measurements only. The probe sends nothing; the owner downloads a JSON file.
- **Hardware:** The reference Chromebook (Celeron, 4 GB).
- **Cost:** €0; about 0.5 day plus the owner's time.
- **Acceptance criteria:** P-1, P-2, P-3 recorded with raw numbers.
- **Status:** Planned (needs the device).
  - Day 1 prepared P-1 and P-2: the probe, `summarise.py` and the owner's procedure in `scripts/device/README.md`.
  - They are self-tested on the development machine only, and no device result is claimed.

### F-19 Film-character voice clone
- **Description:** Using `jarvis-high.onnx`, a Piper voice fine-tuned on 460 film dialogue clips, as V.E.C.T.O.R.'s voice.
- **Objective:** —
- **Capabilities:** —
- **Dependencies:** —
- **Architecture impact:** —
- **Privacy and security:** It clones a real performer's voice without consent. The directive forbids it ("NOT unauthorized cloning of the film actor's exact voice").
- **Hardware:** —
- **Cost:** —
- **Acceptance criteria:** —
- **Status:** **Rejected.** It was measured for engineering comparison only; no audio was kept (voice research §2).

### F-20 Orb as ambient status (proposal)
- **Description:** System activity encoded in the Orb's existing motion intensity only: for example, a slightly faster shell while background research runs, or a single burst when an approval is waiting. Never colour or shape.
- **Objective:** Glanceable status on a screen that otherwise shows only the Orb and the clock.
- **Capabilities:** *new* `hud.orb_motion` (extension).
- **Dependencies:** F-02, and system events from the existing event bus.
- **Architecture impact:** Event → motion-parameter mapping.
- **Privacy and security:** It must not reveal sensitive content; it shows activity only.
- **Hardware:** None.
- **Cost:** €0; about 0.25 day.
- **Acceptance criteria:** Owner preference test; V-4 (identity unchanged).
- **Status:** Proposed. It needs the owner's opinion, since it could distract.
  - *Day 2:* the motion controller already maps activity to motion intensity: research, tasks, notifications and verification results each have an impulse, and the Orb's state follows the Core. Only the Core's state, the wake, home and workspace events are reported today. The rest are unit-tested but not wired (`docs/design/vector-motion-system.md` §2.1).

### F-21 V.E.C.T.O.R. interface identity (Phase C Day 1.1)
- **Description:** The whole application gets the official identity in place of the cyan/teal one. That means pure black, gold and amber accents, a controlled orange glow, white and neutral-grey type, dark transparent chamfered panels with thin lit borders, and the official Orb art wherever an orb appears.
  - It covers the rail, top bar, panels, metrics, activity, modules, intelligence, tasks, knowledge graph, command bar and microphone, dock, dialogs and the 13 workspace windows, in English and Arabic.
  - The existing screens are restyled, not duplicated. Their data and behaviour are unchanged.
- **Objective:** The Orb and the interface read as one product.
- **Capabilities:** `hud.shell` (restyle).
- **Dependencies:** F-01 (the Orb itself is untouched).
- **Architecture impact:**
  - Central tokens in `frontend/src/theme/tokens.css`, with `BRAND` in `tokens.ts`.
  - Shared components: `components/ui/Frame.tsx`, `Wordmark.tsx` and `theme/components.css`.
  - The accent setting now accepts warm accents only; a stored retired accent is dropped.
  - `src/orb/` reads no interface token.
- **Privacy and security:** None. The Guardian approval controls, and the microphone and activity indicators, keep their behaviour.
- **Hardware:** None. No new package.
- **Cost:** €0.
- **Acceptance criteria:**
  - B-0: no cool colour literal in the interface source.
  - B-1: 0 off-brand pixels in 44 rendered views.
  - B-3: visual regression against 13 baselines.
  - V-1, V-2 and V-3 still pass, and the idle home screen is unchanged.
  - The owner's visual acceptance.
- **Status:** Implemented (Day 1.1); waiting for the owner's visual acceptance.
  - The golden/orange interface concept boards named in the request were not available, so the system follows the official Orb art, the idle home reference and the written design language.
  - Design system: `docs/design/vector-design-system.md`. Evidence: `docs/verification/phase-c-day-1.1-rebrand.md`.

### F-22 Reality Engine and modelling workspace (Phase C Day 4)
- **Objective:** Turn ideas into interactive, inspectable 3D models with constrained motion and honest simulation results.
- **Capabilities:** `reality.engine` (new, M2); Guardian capability `reality.modeling` (R0).
- **Dependencies:** `geometry.engine` (rigid transforms), `tools.registry`, Guardian, Core.
- **Architecture impact:**
  - New pure-Python library `vector.reality`, forbidden from importing Guardian, storage, web, numpy or CAD packages.
  - Six tools, migration `0018_reality` and REST under `/api/v1/reality`.
  - A `ModelingPort` injected into Core, wired to the tool path.
  - A lazy-loaded frontend chunk `frontend/src/reality/` (three.js r170, already a dependency).
- **Privacy and security:** Every create, edit and simulation goes through Guardian and is audited. Agents cannot create scenes or set parameters; only the user can. No model output is executed, and Core uses a deterministic parser.
- **Hardware:** WebGL2. The view redraws only on change and lowers its pixel ratio while moving.
- **Cost:** €0. No new package.
- **Acceptance criteria:**
  - Involute gear pair validated before it is called meshed, with ω₂/ω₁ = −z₁/z₂.
  - Deterministic, versioned scene.
  - Core asks instead of inventing critical dimensions.
  - Interactive inspection, editing, exploded and section views.
  - Unimplemented solvers say so.
  - Real browser captures; frame rate on the reference device.
- **Status:** Implemented (Day 4) and waiting for the owner's assessment. The frame rate was measured only under software WebGL, so the reference-device measurement is open. Docs: `docs/reality-engine.md`, ADR-0025. Evidence: `docs/verification/phase-c-day-4-reality.md`.

