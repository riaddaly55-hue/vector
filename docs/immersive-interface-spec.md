# Immersive interface specification

**Status:** Under Review. Written on 2026-12-09; nothing is implemented yet. The pixel targets come from
`docs/design/reference/official/hud-idle-1671x941.webp`. The Orb itself is specified in
`docs/orb-identity-and-motion-spec.md`.

**Principle:** "HIDDEN BY DEFAULT — AVAILABLE ON DEMAND." The home screen shows the Orb, the clock and the date
on pure black, and nothing else. Every capability lives in a workspace the owner opens on demand, and every
workspace shows the same Orb.

## 1. Home screen (idle)

### 1.1 Measured layout

The reference is 1671×941, aspect ratio 1.7758, within 0.1 % of the 1600×900 design stage. It is most likely a
1920×1080 frame scaled by about 0.87. The HUD keeps its existing approach: a fixed stage scaled uniformly to
fit the window (`Shell.tsx` `useStageScale`). Letterboxing is invisible because the background is black.

| Element | Reference px (1671×941) | Stage px (1600×900) | Colour | Notes |
|---|---|---|---|---|
| Background | full frame | full stage | `#000000`: 97.9 % of pixels exactly 0, maximum 19/255 | No vignette, texture, grid or room |
| Orb | centre (835.5, 447.2); art scale 0.699; bounding box (535, 148)–(1141, 746) | centre (800.0, 427.7); art scale 0.669 | The art, unmodified | Spec I-1 to I-7. Nothing beneath it. |
| Clock `21:47:36` | ink box x 106–228, y 16–36 (digit height 21 px) | x 101.5–218.3, y 15.3–34.4 | ≈ `#CECECE` | 24-hour `HH:mm:ss`; light-weight neo-grotesque (to be fitted, §1.3) |
| Date `Thu, Dec 10, 2026` | ink box x 106–232, y 49–62 (cap height 14 px) | x 101.5–222.1, y 46.9–59.3 | ≈ `#B6B6B6` | `weekday short, month short, day, year`; regular weight |
| Accent bracket | diagonal from (30, 10) to (92, 72), then horizontal at y 72–73 to x ≈ 327; orange glow, brightest at the corner and near the right end | diagonal (28.7, 9.6)–(88.1, 68.9); horizontal to x ≈ 313 | Core ≈ `#DCA43C` (sampled at x = 150: RGB 220, 164, 60); glow falls off within about 6 px | It is part of the clock widget and is the only line on the screen |

Nothing else appears on the home screen: no rail, dock, panels, command bar, status chips or instruments. The
existing dashboard (`Shell.tsx`) becomes an on-demand view (§2).

### 1.2 Clock behaviour

- The clock is live and updates every second (`useNow` exists in `Shell.tsx`). The time uses a 24-hour cycle (`hourCycle: "h23"`), as in the reference.
- **English:** `Intl.DateTimeFormat("en-US", {weekday:"short", month:"short", day:"numeric", year:"numeric"})` produces `Thu, Dec 10, 2026`.
- **Arabic:** the date is localised and the whole widget mirrors to the top-right (the bracket mirrors too), following the existing RTL system. The clock keeps Latin digits, as in the reference. Arabic-Indic digits are a setting, off by default; this is a **decision for the owner**.
- **Fixed fixture for pixel tests:** `?fixture=hud-idle` freezes the clock at 2026-12-10 21:47:36 local time and the Orb at motion phase 0 (the exact art). It reuses the existing canonical-capture mechanism (`frontend/src/render/canonical`, `STILL_TIME`). The fixture is available only in dev and QA builds.

### 1.3 Typography fitting

The face in the reference is a light neo-grotesque. Inter is already bundled (`@fontsource/inter`). Weight,
size and letter-spacing will be fitted to the ink boxes with the existing `scripts/visual_qa/fit_type.cjs`.
Targets: ink box edges within ±1 px, cap height within ±0.5 px, and the advance width of "21:47:36" within ±1 %.
If Inter cannot meet them, the result is reported as a measured difference. No other font is guessed or
installed without a licence check.

## 2. Workspaces: hidden by default, available on demand

### 2.1 Opening and closing

| Trigger | Behaviour | Permission |
|---|---|---|
| Keyboard | `Ctrl/⌘+K` opens a command palette listing the 16 workspaces. `Alt+1…9` opens favourites. `Esc` returns home. | None |
| Pointer | Clicking the Orb opens the palette. | None |
| Voice | "Open research", "افتح البحث". Recognised locally (`docs/voice-model-integration.md` §6). | Microphone consent and a visible indicator |
| Gesture (opt-in) | Navigation gestures limited to R0–R1 UI actions | Camera consent and a visible indicator. **Never authorises anything** (§3). |
| Proactive (later) | A suggestion chip near the clock. It never opens a workspace by itself. | — |

**Transition.** The Orb moves and scales uniformly to its workspace position: the same Orb, never redrawn.
The workspace fades in over 300 ms; with `prefers-reduced-motion` the change is instant. One workspace is open
at a time, which keeps memory low on the Chromebook. `Esc` or the Orb returns home.

**Orb position in a workspace.** The default is the top-left anchor at art scale 0.18, keeping the clock beside
it. A workspace may request "centre-large" (for example Voice), at art scale 0.45. Positions and scales are
uniform transforms only (I-2).

### 2.2 The 16 workspaces

The capability IDs and maturity come from `backend/src/vector/config/capabilities.yaml` (M1 = design only,
M2 = started, M3 = completed and tested in CI). "Existing UI" means one of the 13 current screens or panels.
All existing UI is styled in the superseded cyan theme and must be restyled (§4). *Phase C Day 1.1: done for
all existing UI (§4).*

| # | Workspace | Backend capability (maturity) | Existing UI | Status |
|---|---|---|---|---|
| 1 | Voice | `voice.layer` M1, `voice.conversation` M1 | None | New. Transcript, mic control and indicator, voice selection (explicit), levels. |
| 2 | Research | `research.engine` M2 | `ResearchScreen` | Restyle and wire to research runs |
| 3 | Task Execution | `core.planning` M2, `core.execution` M1, `agents.runtime` M2 | `PlannerScreen`, `TasksPanel`, `DeviceScreen` (tools) | Restyle; plan DAG and task board |
| 4 | Guardian | `guardian.policy`, `.approvals`, `.audit`, `.api_auth` M3; `guardian.taint` M2 | Guardian drawer | Promote to a workspace: approvals, audit chain, permissions (mic, camera, devices) |
| 5 | Memory | `memory.short_long` M2, `memory.knowledge_graph` M1 | `MemoryScreen`, `KnowledgeGraphPanel` | Restyle |
| 6 | Multi-Agent | `agents.roster` M2, `agents.runtime` M2 | `AgentsScreen` | Restyle |
| 7 | Scientific Computing | `scicomp.engine` M2 | None (API only) | New UI over the existing API |
| 8 | Simulation | `simulation.engine` M2, `simulation.earth_twin` M1 | None | New UI. 3D views lazy-load three.js. |
| 9 | Engineering | `engineering.intelligence`, `design.engine`, `geometry.engine`, `concepts.engine` M2 | `Explain3dScreen` (UI only) | New UI. Geometry previews lazy-load three.js. |
| 10 | Programming | `programming.intelligence` M2 | None | New UI over the existing API |
| 11 | Discovery | `discovery.engine` M2, `core.reasoning` M2 | None | New UI over the existing API |
| 12 | Smart Home | **Not registered** | None | New capability (`docs/new-feature-registry.md` F-12). Local-first, Matter, no real device control without explicit authorisation. |
| 13 | System Status | `kernel.hardware` M3, `router.*` M3 | `PerformanceScreen`, `ModelsScreen`, `SystemPanel` | Restyle |
| 14 | Vision & Camera | `tools.vision` M1, `perception.vision_advanced` M1 | `PerceptionScreen` (UI only) | New. Camera consent and indicator; frames never stored. |
| 15 | Productivity | `proactive.engine` M1, `hud.proactive` M1; calendar and notes **not registered** | `ProactiveScreen` (UI only) | New capability (F-15) |
| 16 | Settings | `kernel.config` M3, `hud.i18n` M3, `platform.cross` M1 | `SettingsScreen`, `PlatformsScreen` | Restyle; add Voice, Permissions and Appearance (Orb tier) |

## 3. Interaction, permissions and indicators (PART 9 and PART 13)

- **Indicators are part of the home layout**, so they are visible in every workspace. They sit in a row beside the clock:
  - a microphone glyph with "Listening" while the mic is open;
  - a camera glyph with "Camera on" while frames are captured.

  They cannot be hidden by workspaces, themes or fullscreen.
- **Never silent.** The mic and camera open only after an explicit action. The browser's own permission prompt and indicator also apply. The HTTP `permissions-policy` currently allows `microphone=(self)` and blocks `camera=()` (`backend/src/vector/api/security.py:22`). Enabling the camera is a reviewed security change made with the Vision workspace. *Day 5: the policy is now `camera=(self)`; the camera starts only after consent in the Spatial workspace and a camera pill is shown while any track is live (ADR-0026).*
- **Authority.**
  - Voice and gestures can navigate and request.
  - Approving an R2+ action needs the on-screen Guardian approval flow.
  - An accidental gesture can never authorise anything.
  - Biometrics (face, voice ID) are opt-in, never the sole factor for critical administrative actions, and never used to identify bystanders.

## 4. Visual language for workspaces

The only UI element in the reference is the clock and its bracket, so the workspace language is derived from
it:

- black background;
- neutral grey text (`#CECECE` primary, `#B6B6B6` secondary);
- thin orange accent lines with a soft glow (`#DCA43C` core);
- no cyan.

The current `theme/tokens` and `theme/accent` palette (cyan default plus user accents) is replaced. A user
accent setting, if kept, must never tint the Orb (I-2). The superseded cyan sheets in `docs/design/reference/`
remain as history only.

*Phase C Day 1.1 implemented this section.* The rules and tokens are in
[`design/vector-design-system.md`](design/vector-design-system.md):
- the accent setting keeps only warm choices and never reaches the Orb;
- every frame carries the clock bracket's accent line;
- gates B-0 to B-3 keep cyan out.

## 5. Screenshot comparison pipeline (PART 6)

The existing pipeline is extended rather than replaced. `scripts/visual_qa/compare.py` already reports MAE,
SSIM, edge F1 and gradient-structure correlation per region, and `shot.cjs`/`canonical.cjs` capture
deterministic frames. The home screen gets a region spec, `scripts/visual_qa/regions/home-idle.json`:

| Region | Metrics |
|---|---|
| Whole frame | MAE, SSIM, edge F1 |
| Orb (bounding box from §1.1) | NCC against the reference, SSIM, mean Lab ΔE, and the identity check against the art (spec §9) |
| Clock and date | Ink-box position and size (px error), colour ΔE, edge F1, SSIM |
| Accent bracket | Line position and thickness, colour profile along the line |
| Background (everything else) | Fraction of pixels exactly 0, maximum value. Pass if ≤ 19, which also enforces "no pedestal" (I-3). |

**Reporting rule.** Every comparison reports these numbers, the diff, edge and SSIM images, and a side-by-side
image. **No result is called "pixel-perfect"**: the report states what was measured and by how much it
differs. Thresholds are in `docs/capability-quality-gates.md` (V-1 to V-4).
