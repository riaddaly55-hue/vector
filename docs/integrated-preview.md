# Integrated Preview (temporary engineering workspace)

The Integrated Preview is a single workspace that lists every approved capability domain and lets
the owner exercise the capability that exists today, against the real gateway. It is a temporary
engineering view in the established workspace style (the missions/research frame, golden on
black, brand tokens only). The Orb identity, the HUD and the theme tokens are unchanged.

Code: `frontend/src/preview/` (`PreviewWorkspace.tsx`, `domains.ts`, `TryPanels.tsx`, `api.ts`,
`messages.ts`, `preview.css`). Tests: `frontend/src/test/preview.test.tsx`.

## What each card shows

1. **Maturity**: the registry entries for the domain (`GET /api/v1/capabilities`, the source of
   truth in `backend/src/vector/config/capabilities.yaml`), with their M-level and label. An id the
   registry does not hold is shown as "not in the registry", never invented.
2. **Live status**: one or two real GET calls made when the hub opens. Facts are the gateway's
   values, labelled; a failure is shown with its HTTP status, code and message.
3. **What is genuinely available**: one sentence per domain, kept to what the code does.
4. **Try**: one real operation, or a link to the workspace that already does it.

| Domain | Status from | Try (real operation) | Link |
| --- | --- | --- | --- |
| Core Intelligence | `/system/status` (`chat_enabled`) | `POST /core/understand` (deterministic, nothing stored) | conversation |
| Model Router | `/providers` | `POST /router/route` (dry run: decides and records, calls no model) | — |
| Multi-Agent | `/agents` | list agents | — |
| Memory | `/memory/capabilities` | `/memory/search` (query, or most recent) | — |
| Missions | `/missions/templates` | list templates | missions workspace |
| Research | `/research` | list researches | research lab |
| Scientific Computing | `/science/status` | `POST /tools/proposals` `science.statistics` (describe) and `math.solve` | — |
| Discovery | `/discovery/capabilities` | `POST /discovery/interpret` (draft only) | — |
| Dataset patterns | `/discovery/capabilities` (`data_tools`) | `POST /discovery/datasets/analyze` on a CSV with a planted y–x relation and noise | — |
| Reality / CAD | `/geometry/capabilities` | `POST /geometry/models` (sphere) then `/check`; volume vs 4/3·π·r³ | — |
| CAD solids | `/geometry/cad/capabilities` | `POST /geometry/cad/plate` (plate with holes); volume vs the 32-gon reference | — |
| 3D Visualization | `/reality/scenes` | list scenes, open one | modelling workspace |
| Simulation | `/science/status` (`science.simulate_ode`) | `POST /simulations` dy/dt = −k·y; y(4) vs e^(−4k) | — |
| Structural / thermal | `/simulation-domains` | cantilever tip deflection vs −PL³/3EI; plane wall vs 350 K | — |
| Programming | `/programming/capabilities` (test execution needs approval) | `POST /programming/projects` (static inspection) | — |
| Voice | `/voice/status` | none: the microphone starts only from its button | — |
| Vision, Gesture | `/perception/status` | none: the camera starts only in its workspace | spatial workspace |
| Spatial / AR | `/spatial/capabilities` (tools, tracking, face recognition off) | none: calibration runs in the perception workspace | spatial workspace |
| Guardian | `/guardian/audit/verify`, `/guardian/approvals` | list pending approvals | approvals |
| Smart Home | `/home` | list simulator devices; turn on `sim.living_room.light` via `POST /home/commands` | — |
| Runtime | `/system/status`, `/tools` | profile, environment, tool execution, hardware | — |

Tool-backed operations go through the existing tool service and Guardian. When an execution comes
back `awaiting_approval`, the card says that nothing ran yet, shows the approval id and offers
"Open approvals" and "Check the execution again" (`GET /tools/executions/{id}`). When a profile
disables tools (`tools_disabled`) or an optional package is missing (`tool_unavailable`), the
refusal is shown as sent.

The only numbers computed in the browser are closed-form references next to the backend value
(arithmetic mean of the typed numbers, 4/3·π·r³, e^(−4k)) with an "agrees/differs" mark; they never
replace a result.

## Endpoints still being built

`api.ts` keeps the `FUTURE_ENDPOINTS` mechanism (a GET probe that shows "Not available in this
build" with the real 404), but it is empty: all six packages it held (structural/thermal
simulation, CAD solids, smart home, spatial, dataset patterns, programming execution) have landed
and their cards call the real endpoints.

## Verification

- `npx tsc --noEmit`: clean.
- `npx vitest run src/test/preview.test.tsx`: 12 tests (mocked API) covering all 22 cards, registry
  maturity, live status, the 404 probe, statistics with the independent mean check, a Guardian hold
  and the approvals link, a refusal shown as sent, sphere volume against 4/3·π·r³, Arabic RTL,
  workspace links and that `getUserMedia` is never called.
- Every request body was also sent to the real gateway (test profile, `TestClient`): all status
  GETs answer 200, the probes 404; `science.statistics` completed with mean 5.0; the sphere of
  r = 50 mm checked with volume 5.235987755982989e-4 m³, equal to 4/3·π·0.05³; `math.solve` and the
  ODE were refused with `tool_unavailable` because the base install has no sympy/scipy (the cards
  show exactly that).

Browser run against a real gateway (`scripts/e2e/chat_stack.py --mode mock`, then
`node scripts/e2e/preview_e2e.cjs <url-file> [out-dir]`), 13/13 checks on 2026-12-15:
22 cards and no unavailable probes; the plate is valid with volume 74302.8439 mm³ (equal to the
32-gon reference); the planted y–x relation survives FDR and hold-out (2 patterns, noise rejected);
cantilever |deflection| 0.0016666667 m agrees with PL³/3EI; plane-wall mean 350 K agrees; the
simulator light turns on and is verified; spatial reports 7 tools, no tracking, no face recognition;
"make a 120x80x8 mm plate…" typed in the command bar is answered by the CAD engine and labelled
"Engine result · selected by rules, no model"; `getUserMedia` is never called.

## Limits

- It is a preview: no persistence of its own, no charts, no editing; deeper work happens in the
  linked workspaces.
- Statuses are read once when the hub opens (no polling).
- Escape closes the hub; the shell's own Escape-to-home check must also know the hub is open (see
  the integration notes).
- Voice, vision, gesture and spatial have status only; the hub never starts a microphone or camera.
