# Phase C Day 4 verification: Reality Engine

**Base:** `c6d8d84` (Phase C Day 3 with its CI results).
**Commits:** `f41bd0c` (library), `4bf673c` (integration), `75c01e9` (workspace), `73cc805` (viewer
performance, Arabic value order, e2e scripts), and the commit that adds this document.

**Request:** the owner's "Day 4 — Reality Engine: realistic modeling, simulation & visualization". It asks
for a foundation, proven by one complete vertical slice:

> natural language → engineering spec → 3D model → assembly → simulation → analysis → iteration

The demonstrator is two interlocking involute gears.

**How everything below was produced:**
- **Environment.** The development container: 4 vCPU, no GPU. Headless Chromium renders WebGL with
  **SwiftShader, on the CPU**. **Nothing was measured on the reference Chromebook or on any GPU.**
- **No model.** Core's modelling path is a deterministic parser. No language model is consulted, and none
  is claimed. The gateway runs with the e2e mock provider (`scripts/e2e/chat_stack.py --mode mock`), whose
  canned text is never used by this path.
- **Unchanged.** No new package; no paid service. The Orb, its art, geometry, animation and the idle home
  screen are unchanged.

## Results at a glance

| Requirement | Result | Evidence |
|---|---|---|
| Renderer-independent, versioned, reproducible scene | **Done.** `reality.scene.v1`, canonical JSON, SHA-256 digest; the same request always gives digest `2b21f85e8a…`; edits create versions | `test_reality.py`; §Scene |
| Parametric geometry with retained parameters | **Done.** Parameters with units and provenance; an edit regenerates what depends on it | §Geometry; screenshot 07 |
| PBR materials; visual ≠ engineering accuracy | **Done.** Appearance and engineering data are separate; densities are labelled "typical handbook value"; the header states that shading is not an engineering result | screenshots 01, 06 |
| Fixed, revolute, prismatic joints, gear relations, deterministic time | **Done.** Closed-form solver; browser matches backend to 1e-12; animation tagged `kinematic` | `reality.test.ts`; §Kinematics |
| Modular simulation, no fake solvers | **Done.** Registry with 1 implemented and 10 `not_implemented` solvers, each saying so | screenshot 08 |
| Involute gears, validated before "meshed"; ω₂/ω₁ = −z₁/z₂ | **Done.** Six checks including a sampled interference sweep; ratio −0.6667 checked three ways | §Gear pair |
| Interaction: camera, inspect, hide/show, dimensions, materials, pause/resume, reset, relationships, exploded, section | **Done**, all exercised in a real browser | e2e; screenshots 01–08 |
| Core integration with clarification, Guardian preserved | **Done.** The directive sentence → Core asks for the module → "2 mm" → scene built through Guardian → workspace opens | e2e; screenshots 09–10 |
| No arbitrary model-generated code executed | **Holds.** The parser produces a pydantic-validated request; nothing is evaluated | §Security |
| Default home not replaced; no Orb change; no new dashboard panels | **Holds.** The workspace is its own layer; the home chunk contains no three.js | e2e check 1; build |
| Performance measured | **Measured under SwiftShader only.** About 3 fps at 2× device scale, 11k–62k triangles | §Performance |
| Real browser captures and a recording | **Done** (Chromium, deviceScaleFactor 2) | §Captures |

## Scene
- **Request:** 24 and 36 teeth, module 2 mm, plus defaults stated as defaults. It builds 7 components (base,
  two side plates, two shafts, two gears), 2 revolute joints, 1 gear coupling and 1 driver.
- **Reproducibility:** the canonical JSON is 14 200 bytes. Building the same request twice gives the same
  digest.
- **Editing.** An edit (`set_parameter`, `set_material`, `set_visible`) creates a new version and records it
  in the append-only `reality_version` log. Two cases are rejected:
  - setting a derived parameter: "parameter ratio_overall is derived and cannot be set directly";
  - an out-of-range tooth count.

## Geometry (backend, pure Python)

| Component | Triangles | Closed and oriented | Volume error vs analytic | Mass (typical density) |
|---|---|---|---|---|
| Gear 1 (24 teeth, steel 1045) | 3 840 | yes | 6.5e-15 | 0.197 kg |
| Gear 2 (36 teeth, brass C360) | 5 664 | yes | 2.8e-14 | 0.520 kg |
| Shaft (hardened steel) | 384 | yes | 4.1e-16 | 0.097 kg |
| Rear side plate (aluminium 6061) | 356 | yes | 9.3e-16 | 0.079 kg |

- **Timings, 2-gear pair:**
  - template with pair analysis: 100 ms;
  - geometry: 65 ms;
  - kinematics: 0.16 ms.
- **8-gear train:** 932 ms in all.
- **Edit z₁ 24 → 30:** 111 ms in the library, regenerating all 7 components because the centre distance,
  and so the frame, changes. A material or visibility edit regenerates nothing ("restyled").

## Gear pair (24/36, m = 2 mm, α = 20°, backlash allowance 0.1 mm)

| Check | Value |
|---|---|
| Centre distance | 60.000 mm = m(z₁+z₂)/2 (standard) |
| Contact ratio | 1.647 (≥ 1.2) |
| Flank clearance, measured over one pitch | 47.2–49.2 µm |
| Flank clearance, theory | 47.0 µm |
| Tip clearance | 0.500 mm |
| Interference sweep | none (sampled) |
| Speed ratio | law −0.666667, series −0.666667, expected −24/36 = −0.666667, opposite directions |
| At 12 rpm on gear 1 | gear 2 turns at −8.00 rpm |

- **Rejected requests:**
  - a centre distance of 59 mm: "less than the standard 60.000 mm: the teeth would interfere (profile shift
    is not supported)";
  - a tooth count of 5.
- **After the edit to 30/36:** centre distance 66 mm, ratio −0.8333, contact ratio 1.673, clearance
  47.0–49.3 µm.

## Kinematics
- **Laws** (2-gear pair): `j_shaft_1` 1.2566 rad/s (12 rpm) and `j_shaft_2` −0.8378 rad/s. The initial
  phase is π + π/36.
- **Browser parity.** `frontend/src/test/reality.test.ts` reproduces the backend poses from a golden fixture
  at t = 0, 0.37, 1.7 and 12.5 s within 1e-12.
- **Pause and reset.** In the browser, pausing stops simulation time (checked) and reset returns it to
  t = 0.00 s (checked).

## Core integration (real gateway, real WebSocket, Guardian, SQLite)
1. The command bar receives the directive's own sentence: "Create a mechanical assembly with two interlocking
   gears. Make the primary gear have 24 teeth and the secondary gear have 36 teeth."
2. **Core asks instead of inventing.** It replies with a notice labelled "not a model answer": "I won't
   guess critical dimensions, so I need the module…". It also states the defaults it would otherwise use.
3. The answer "2 mm" is merged with the pending request. `reality.create` runs through `ToolService` and
   Guardian, the scene is stored, and the workspace opens on it.
4. The reply is templated from the validated scene and attributed to "vector.core rules (not a model)".

Backend tests also cover:
- a direct build;
- an impossible assembly → blocked, nothing stored;
- an ordinary question → not intercepted;
- the Arabic flow;
- an agent actor → forbidden from creating scenes.

**No real language model was involved.** This is a deterministic integration, not a model integration.

## Browser end-to-end (`scripts/e2e/reality_e2e.cjs`, real gateway): 16/16

1. The home screen loads without the workspace chunk; the chunk loads on demand.
2. The workspace form creates the 24/36 pair; the backend stores version 1.
3. The relationships panel shows −24/36.
4. Paused time does not advance; reset returns to t = 0.
5. The inspector shows a selected part; hide and show.
6. Exploded and section views.
7. A material change creates version 2 (brass → acetal).
8. A dimension edit (z₁ 24 → 30) updates the ratio to −30/36.
9. The kinematic solver passes its ratio checks; the other domains are labelled not implemented.
10. Core: the clarification, then the build; the workspace opens; a second scene exists.
11. Arabic: the workspace is right-to-left.
12. No page errors.

## Performance

**SwiftShader only. These numbers describe CPU software rendering, not a GPU.**

**Viewer, 2-gear pair, 1600×900 viewport at deviceScaleFactor 2:**
- create → first frame: 6.5 s (backend about 0.4 s; the rest is first shader compilation and frames under
  software WebGL);
- while turning: 2.9 fps, settling at pixel ratio 0.75;
- CPU submit time 0.9 ms per frame (the GPU-side cost is not visible from JavaScript);
- JS heap 14–22 MB.

**Scaling** (`scripts/e2e/reality_scaling.cjs`, deviceScaleFactor 1; backend times include Guardian and
SQLite):

| Gears | Create | Geometry fetch | Payload | Open → first stats | fps | Triangles | JS heap |
|---|---|---|---|---|---|---|---|
| 2 | 388 ms | 201 ms | 721 KB | 1.2 s | 3.3 | 11 284 | 17 MB |
| 4 | 563 ms | 79 ms | 1.3 MB | 1.6 s | 3.4 | 20 580 | 17 MB |
| 8 | 1 219 ms | 104 ms | 2.7 MB | 1.9 s | 3.9 | 42 212 | 17 MB |
| 12 | 1 448 ms | 132 ms | 4.0 MB | 2.0 s | 4.0 | 62 172 | 17 MB |

**Findings:**
- **Pixel-bound.** The frame rate does not fall as triangles grow 5.5×. Under software rendering the cost
  is per pixel (physical shading, soft shadows), not geometry.
- **Transmission pass removed.** It halved the frame rate and blurred the gears behind the clear plate.
  See-through plates are now plain alpha.
- **Adaptive rendering.** The view draws only on change. While moving, it lowers the pixel ratio after two
  slow seconds. After 400 ms at rest it draws one full-resolution frame, so still images stay sharp.
- **Edit round trip.** In the browser it took 7.9 s, against 0.19 s on the backend (edit) plus 0.02 s
  (geometry fetch). The remainder is software rendering competing for the same 4 CPUs; on a GPU it should
  disappear, but that is unmeasured.
- **Still unknown:** frame rate on a GPU and on the reference Chromebook.

## Captures
Captured in Chromium at deviceScaleFactor 2 against the real gateway (session scratchpad, not committed):

| File | Shows |
|---|---|
| `00-home-unchanged.png` | Idle home screen (Orb, clock, date), untouched |
| `01-workspace-default.png` | The 24/36 assembly, relationships and solver list |
| `02-selected-part.png` | Gear 2 inspected: material, triangles, volume, mass with its source |
| `03-hidden-part.png` | Base plate hidden |
| `04-exploded.png` | Exploded view |
| `05-section.png` | Section view (no caps) |
| `06-material-changed.png` | Gear 2 changed to acetal, version 2 |
| `07-edited-z30.png` | z₁ = 30: geometry, ratio and centre distance updated |
| `08-simulation.png` | Kinematic solver result with ratio checks |
| `09-core-clarification.png` | Core asks for the module |
| `10-core-built-scene.png` | The Core-built scene in the workspace |
| `11-arabic.png` | Arabic, right to left |
| `reality-demo.mp4` | The whole e2e run, 189 s, real time under SwiftShader (slow frames are visible) |

**What the captures support.** They show a real-time PBR rendering. They do **not** demonstrate
photorealism, and nothing here is a production-grade simulation.

## Security
- **Tools under Guardian.** Every scene operation is one of six tools under the R0 capability
  `reality.modeling`, so Guardian decides and audits it.
- **User-only actions.** Only user actors may create scenes or set parameters; agents may read, inspect,
  simulate and restyle.
- **No code execution.** Core's parser emits a `GearTrainRequest` validated by pydantic (`extra=forbid`,
  bounded lists and ranges). No text is evaluated, no code is generated, and nothing from a model reaches
  the geometry or the renderer.
- **Import contract.** The library may not import Guardian, persistence, providers, Core, the web stack,
  `subprocess`, `socket`, `os`, numpy or CAD packages (import-linter).
- **Size limits.** At most 400 components, 400 joints, 200 parameters, 12 gears and 400 teeth per gear.

## Tests

| Suite | Result |
|---|---|
| `test_reality.py` | 75 passed |
| `test_reality_integration.py` | 12 passed |
| Backend full suite (local) | 1,144 passed, 5 skipped (the real-model voice tests) |
| Frontend vitest | 148 passed (`reality.test.ts` 8, including backend parity and command parsing) |
| Browser e2e `reality_e2e.cjs` | 16/16 |
| CI on `4bf673c` (integration) | Security, Frontend, Backend 3.12, Backend 3.13 and Backend extras all succeeded (run 49130731211) |

## Final gates
Local, after the last code change:
- backend pytest 1,144 passed and 5 skipped;
- registry and Reality tests rerun after the registry edit: 114 passed;
- ruff check and format clean;
- mypy clean on 304 files;
- import-linter 25 contracts kept;
- frontend vitest 148 passed;
- `tsc --noEmit` and the production build clean, with `WebGLRenderer` only in the `ModelingWorkspace`
  chunk;
- secret scan 0 findings.

The CI result of the last commit is given in the final report.

## Commands

```bash
uv run --project backend python scripts/e2e/chat_stack.py --mode mock --data-dir /tmp/vx --url-file /tmp/url
```

```bash
node scripts/e2e/reality_e2e.cjs /tmp/url /tmp/shots --video
```

```bash
node scripts/e2e/reality_scaling.cjs /tmp/url /tmp/scaling.json
```

## Not done, and limits
- **Hardware.** No GPU or Chromebook measurement. The frame-rate gate on the reference device is open.
- **Geometry:**
  - no 3D booleans, fillets, B-rep or STEP;
  - spur gears only;
  - no profile shift, no trochoid root, no root fillet.
- **Section:** no caps, and the plane cannot be moved.
- **Edits and payload:** a tooth-count edit regenerates every component, because the frame follows the
  centre distance. Geometry travels as base64 JSON (721 KB for the pair), not binary glTF.
- **Solvers:** only kinematics. No dynamics, contact, stress, thermal or other domains.
- **Language:** component and parameter labels are English in the Arabic workspace.
- **Core:** the parser is rule-based and covers gear assemblies only. A model-assisted extractor is not
  built, and no real model was used.
- **Assessment:** waiting for the owner. The next phase does not begin until Day 4 is assessed.
