# Next actions, blockers and owner decisions

This page is where a new session starts. Keep it short and update it at the end of every session.
Maturity and evidence are recorded in [`vision/capability-catalog.yaml`](vision/capability-catalog.yaml),
not here. The mapping from the final vision to the catalog is in
[`vision/final-vision-traceability.md`](vision/final-vision-traceability.md).

## Checkpoint (2026-12-28: directive 5, one request for the whole studio)

- Passed 4/5 since: robot arm integration test, capabilities 8 and 16, and H (`machine.studio`, one request for the whole studio, second review).
- Milling (4): passed the ninth review with 4/5; a narrow ledge that hid coarse steps is fixed with tests.
- Enclosure (B2) and four-legged machine (B3): **4/5, passed**. The step of the machine stays inside the hip limit at every size (test).
- Arm (B1), rendering (D) and strength (F): evidence renewed, one independent review of the three is running.
- Blender lighting was four times too strong and turned metal white; fixed, still and turntable made again.
- Next: findings of that review; hologram run and review of G; studio (A): measure the rebuild times again on a quiet machine, then its
  second review; then the full suite, capability catalog and milestone report.
- Optional for B3: end cap for the hood, less light on the middle top plates, a film that goes round the machine.
- Not shown for lack of a graphics card: 30 pictures a second in the studio, 25 a second and 100 ms with the hologram.

## Checkpoint (2026-12-27, night: reviews of 4, 8, 9, 13, 16, `system.*` and the arm)

- **Passed 4/5:** 9, 13, `system.*` (10 to 12). **3/5:** 4, 8, 16 and the robot arm; their findings are fixed with tests, second look open.
- Next: that second look, full suite, then the transforming enclosure of directive 5 (B2, `forge/designs/enclosure.py`, not wired in yet).

## Checkpoint (2026-12-27, late night: 17 passed, robot-arm evidence)

- Third review: 17 **4/5, passed**; 16 3/5 (correct sentences like "of about 400" and names like "316L" were not read). Fixed: on the
  reviewer's set 31 of 31 correct sentences are read and none of 34 traps counts as certain. Security audit of 15 to 17: **passed**.
- Robot arm from one chat message, English and Arabic, with a full-window view: `docs/verification/d4-arm/`.
- Open: fourth review of 16; reviews of the robot arm, `system.*`, 4, 8, 9; full suite.

## Checkpoint (2026-12-27, night: second review and third audit of 15 to 17)

- Second review: 15 **4/5, passed**; 16 and 17 3/5. Third audit: eight of nine findings closed, one medium gap (order of steps in a repaired plan).
  All are fixed with tests: only a plain name owns a value (`research/figures.py`), only pure rates settle the time unit, `t` and `T` are two
  columns, a repair keeps the finished steps in front. Open: third review of 16 and 17, a last look at the repair fix.
- HUD: words typed right after the page opens are kept and sent once the server has answered.
- Next: robot-arm integration evidence and review, then review of 4, 8, 9 and `system.*`.

## Checkpoint (2026-12-27, evening: review and second audit of 15 to 17 fixed)

- Independent review of 15, 16 and 17: 3/5 each. Second security audit: not passed (1 high: a table heading could freeze the server). All
  findings are fixed with tests. Next: second review and a short third audit, then review of 4, 8, 9 and `system.*`, then the robot-arm integration test.
- Changed for plans: a step fed by a web page, paper or file is proposed as `system:plan`, so Guardian asks before it writes or goes online;
  answers that quote such text are not remembered as verified results.

## Checkpoint (2026-12-27, later: capabilities 16 and 17 built)

- Audit of 15 and 16 did not pass; all 12 findings fixed (`tests/test_untrusted_text.py`). Second audit, with `lab.compare`, is open.
- Capability 17: view Test data in the virtual lab, `lab.compare`, chat EN/AR. Review open.
- Next: one independent review of the open capabilities (4, 8, 9, 15, 16, 17, `system.*`), then the robot-arm integration test.

## Checkpoint (2026-12-27: telemetry audited, long projects built)

- Telemetry: live view in the HUD; security audit done (one medium finding: odd frame counts could stall the server; fixed with
  six low ones). Independent review open.
- Capability 15 (long projects) built: `project.board`, `project.edit`, HUD board. Audit and review open.
- Next: capability 16 (deep research), the rest of 17, then the robot-arm integration test.

## Checkpoint (2026-12-24: slicing, milling and electronics built)

- Built since: print layers and milling paths (`docs/machine.md`), electronics lab (`docs/electronics.md`), robot arm in one request.
- #8: seventh review 3.5/5 (small changes of large values); fixed; eighth review **4/5, passed**, its small fixes made. Electronics: audit passed after ten fixes.
- Telemetry link and wearable display: calculations, live channel and bridge built; the HUD view is next.
- Owner, later: simavr is GPL 3 as far as known (only matters if VECTOR is passed on). Open: review of the electronics tools; one review of robot arm, `system.*`, drawings,
  slicing and milling; then capabilities 9 (telemetry link), 15 (long projects), 16 (deep research) and 17 of directive 4.

## Checkpoint (2026-12-23, late night: #8 reworked, machine systems built)

- #8: first review 2/5; equation solver, limits, best value and failure rules rewritten. Second review is the open step.
- New: `vector.systems` and eight `system.*` tools (control, battery, heat, failures, reliability, stop logic; `docs/systems.md`).
  Open for them: chat rules, a HUD workspace, audit and review.
- Next: **robot-arm integration test**: one request through materials, reach, size, assembly, loads, actuators, FEA, control, battery,
  heat, failures, drawings, parts list and report. Then the open D5 items.

## Checkpoint (2026-12-23, night: M7 passed, #8 built)

- All M items passed their reviews (4/5). #8 built: virtual laboratory (`docs/lab.md`); audit and review running.
- Next: fix what they find; then the **robot-arm integration test** (one chat request through the whole chain); then the
  open D5 items (A re-review, D, B1 to B3, G, H) and planner runs with the newest tools.
- Open: values typed from memory (materials, sensors, LEDs) must be compared with data sheets.

## Checkpoint (2026-12-23, evening: M5 passed, M7 built)

- M1 to M6, M8 and M9 passed their reviews (4/5). M7 built: materials test lab; audit and review running.
- Next: fix what they find; then **#8** (research from idea to report, with evidence labels), then the robot-arm
  integration test. Re-review of D5 A is open.
- Open: material, sensor and LED values were typed from memory and must be compared with data sheets; foams with
  published drop tests; planner runs with the newest tools.

## Checkpoint (2026-12-23: M9, M1, M3 passed; M2, M4, D5 A in review)

- Status per item: [`directive-6.md`](directive-6.md). Running: re-review of D5 A and M2, first review
  and audit of M4.
- Next: fix what the reviews find, then **M6 (HMD optics, audio, wireless) and M8 (lighting)**, then M5/M7,
  then #8, then the robot-arm integration test.
- Open: values of the sensor library must be compared with the data sheets (no access from here);
  multi-step planner runs with the new tools.

## Checkpoint (2026-12-22, evening: M9 and M1 built)

- M1 and M9 are built, audited and fixed at 1e929d4 (full suite 2240 passed, 16 skipped; base
  install 1853 passed, 202 skipped; vitest 355; CI green). Independent re-review is the open step.
- Next: re-review M1, M9 and D5 A/C/E, fix blockers, then **M3 actuators and M2 robotics**.
- Every new tool also needs: `PLANNER_TOOLS`/`ENGINE_OF`, `RESULT_SHAPES`/`EXAMPLES`, the word gate
  in `core/orchestrator.py`, and preferably a strict recogniser in `core/engines.py`.
- Open: a planner run that uses the flight tools in several steps (Gemini free quota resets 08:00 UTC).

## Checkpoint (2026-12-22, DIRECTIVES #6/#7/#8 received — owner priority)

- Plan and boundary note: [`directive-6.md`](directive-6.md). **Next: phase 1 = #7 owner-first**
  (Core/Planner/Chat/Agent prompts, HUD owner settings panel persisted in project memory,
  >=40 owner-prompt tests EN+AR, reviewer tone scores). The safety module stays unchanged.
- D5 state at the switch: F reviewer blockers fixed in `f1ab250` (design-derived load,
  junction fillets, 3.06 % convergence on 23k/33k/52k nodes, runs on the standard profile).
  Open D5 items: A (selection, screenshots, rebuild log), C drag-in/mate, D fps at 500k and a
  timed 1080p still, E studio motion, B2, B3, G, H; reviewer re-score pending.

## Checkpoint (2026-12-22, SUPERVISOR DIRECTIVE #4 — engineering capabilities)

- Cap 5 (body model, `forge.body` 0.2.0): done. Independent review REJECT, 3 blockers fixed;
  security audit LOW, fixed. Report:
  [verification/d4-report-cap-5.md](verification/d4-report-cap-5.md), which also closes D2 and
  hands off D3. **Next: cap 6 multibody (MuJoCo 4.2.0 on PyPI)**, then 10 control → 8 electronics.
- CI cannot start: GitHub billing or spending limit (owner).

## Checkpoint (2026-12-21)

Plan and status: [`directive-4.md`](directive-4.md). Pushed through the cap 3 review-fix commit (see `git log`).

- Caps 1 (CAD) + 7 (materials): built, in the HUD and chat, reviewed, fixes in `b13b799`.
- Cap 2 (FEA, gmsh + CalculiX): done, reviewed (approve with fixes); fixes in `425f4a6`
  (load_path check, curved tet10 volume, pre-mesh node estimate, solver memory reservation,
  LE1 recogniser). Full suite after fixes 1847 passed / 11 skipped; vitest 289.
- Cap 3 (structural optimization, `forge.optimize`): truss sizing (three-bar 0.000 %, ten-bar
  5060.85 / 1593.2 lb as published), SIMP topology (tie bar −0.2 % vs bar theory), FEA sizing
  (cantilever height −0.15 % vs Timoshenko) — [verification](verification/d4-opt.md); chat,
  planner, REST, HUD view and Preview card live-checked. Security audit LOW and independent
  review (REJECT, 5 blockers) both done; all blockers and findings fixed (load-path check,
  gradient check through filter/projection, bounded OC bisection, tie-bar validation and chat
  spec, Illinois sizing, time budgets, non-finite handling, recogniser guards). Full suite after
  fixes 1861 passed / 11 skipped; vitest 292. Next: one report for caps 1/7 + 2 + 3, then cap 5.
- Tool definitions are versioned (`forge.cad_*` 0.2.0, `forge.fea` 0.3.0, `forge.optimize` 0.1.0,
  `earth.earthquakes` 0.2.0); `tests/test_tool_digests.py` fails when a definition changes
  without a version bump (refresh: `UPDATE_TOOL_DIGESTS=1 uv run pytest tests/test_tool_digests.py`).
- Earth twin: round 1 merged in `5754ea9` (fixes `1cebf24`); round 2 (Gutenberg–Richter
  b-value tool `earth.gutenberg_richter`, monthly completeness, matched-day anomaly) merged;
  reviewed, fixes in `425f4a6`. USGS and Open-Meteo hosts still blocked by this environment's proxy.
- Order after optimization: 5 body → 6 multibody → 10 control → 8 electronics →
  11 thermal → 12 safety → 9 sensors → 13 HUD sim → 4 manufacturing → 14 polymer →
  17 experiments → 15 long projects → 16 deep research → robot-arm integration test.

## Last session (2026-12-21, SUPERVISOR DIRECTIVE #2 — missions with memory, agents and a visible plan)

All D2 steps are implemented and visible in the HUD (preview rows 11–17). Pushed through
`842fdb5`+docs. CI was green on `91b8651`.

| Commit | What | Evidence |
|---|---|---|
| `3f28d27`, `01f3910` | D2.1–D2.5 (visible plan, pause/resume, durable runs, memory as context, team plans); answer-coverage check | try e2e PASS 33/33 and 32/33 |
| `619627f`, `75f5ace` | independent-review fixes: safety boundary (Core chat and Missions planner), empty-template / device-setting / rejection honesty, plan-memory supersede, needs-review label | reviewer: REJECT → REJECT → APPROVE WITH NOTES |
| `91b8651` | device-setting check reads the filled answer | try e2e PASS 29/31 (2 × Gemini 503); full suite 1662 passed / 6 skipped; CI green |
| `0389fb9`, `842fdb5` | review notes; unit "-" = dimensionless; text-written references read the tool output | unit tests; not yet in an acceptance run |

| (this commit) | supervisor unblock: Research agent standing grant (owner decision 3a) with the HUD tag; 30/60 s busy backoff; smoke e2e per push; acceptance scoring 3b ("multi-engine chaining" metric). Security-auditor pass (RISK HIGH) fixed: boundary normalisation and new rules, all free-text entry points and resumes guarded, grant matched to the real tool request id and pinned to api.openalex.org, plan and mission steps proposed `derived_from` their inputs (taint), busy retry on provider codes only | unit + integration tests; full gates (see the report) |

Acceptance (31 held-out live missions): run 1 22/31, run 2 24/31 (1 wrong-verified, since fixed),
run 3 21/31 (0 wrong-verified; 21 Gemini 503s), run 4 28/31, run 5 28/31, **run 7 29/31 (94 %, 0 wrong-verified) on the final code
`4e95eaf`: target met.** Try e2e 36/36; restart check PASS (2026-12-22). Details:
[core-model-planning](verification/core-model-planning.md#directive-2-acceptance-held-out-live-missions-2026-12-21).

## Exact next actions (in order)

1. Directive #2: **closed on 2026-12-22.** Acceptance run 7 scored 29/31 with 0 wrong-verified,
   try e2e passed 36/36, and the restart check passed. Two items remain open:
   - a second red-team round on the safety boundary (security-auditor);
   - number formatting in plan answers (30-digit decimals, raw solution JSON).
   Directive #4 continues: capability 5 is done; capability 6 (multibody, MuJoCo) is next.
2. Breadth items still missing from the Integrated Preview:
   - runtime: hybrid/cloud mode switching (only the local profile is real);
   - voice: an end-to-end spoken loop verified with real audio through the Core;
   - Core recognisers for smart-home commands (needs a device lookup) and simulations.
3. `core.context.graph`: Core reads related works, concepts and linked researches of the current
   project from the knowledge graph as context (never as evidence).
4. CAD results viewable in the modelling workspace (mesh solids are returned but not rendered).
5. Research: claims, contradictions and hypotheses views; a fresh live run for the PDF fixes.
6. Memory workspace (temporary functional UI): inspect, correct, delete, export.
7. Answer quality with the local model (Arabic factual reliability); a groundedness check.
8. Secrets vault on a real OS keyring; semantic-memory evaluation in Arabic.

## Blockers

- Planning depends on the Gemini free tier (owner-authorized). If quota runs out, the fallback is the
  local 4B model, which is slow and unreliable for planning.
- The Coordinator takes 6–8 minutes per consolidation on this CPU-only container.

## Owner decisions pending

1. Decided (Directive #2 unblock): the Research agent runs `web.search_scholarly` (public,
   read-only) under the owner's standing grant, audited and tagged in the plan card. Turn off with
   `VECTOR_RESEARCH_AGENT_SEARCH_GRANT=false`.
2. Mission-scoped approval grants (documented as a future option only; not implemented, because it
   raises agent autonomy).
3. Whether to keep the Gemini free tier long term (key rotation: decided, keep the current key).
4. Whether approved-but-unused approvals should keep surviving a restart (today they are reloaded and
   stay usable until their original deadline).
5. Approval storage: keep in `audit.db` or move to `vector.db`.
6. Whether agent-initiated CAD exports into the workspace should need approval (today they are
   create-only writes inside the workspace; flagged by the CAD package).

## Deferred by owner

Final Orb animation, final HUD polish, smart glasses.
