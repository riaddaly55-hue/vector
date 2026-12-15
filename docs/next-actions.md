# Next actions, blockers and owner decisions

This page is where a new session starts. Keep it short and update it at the end of every session.
Maturity and evidence are recorded in [`vision/capability-catalog.yaml`](vision/capability-catalog.yaml),
not here. The mapping from the final vision to the catalog is in
[`vision/final-vision-traceability.md`](vision/final-vision-traceability.md).

## Last session (2026-12-15, Integrated Preview wave 1)

Seven work packages were built in parallel and integrated on this branch, plus Core engine
selection. Breadth first: each is a first vertical slice, not a finished domain.

| Commit | What | Verified by |
|---|---|---|
| `deed8bc` | Core selects engines by rules (solve, differentiate, integrate, simplify) through the tool service and Guardian; Integrated Preview hub | `test_core_engines.py`, `preview.test.tsx`, CI 5/5 |
| merges up to `ce3e9c5` | Smart home (simulator + Home Assistant adapter, R1/R4), structural/thermal simulation, dataset pattern discovery, spatial calibration/pose/measure/depth/anchors, CAD mesh solids (CSG, extrude/revolve, STL), programming execution (approved test runs, branch commits) | `test_home.py`, `test_simulation_domains.py`, `test_discovery_patterns.py`, `test_spatial.py`, `test_cad_csg.py`, `test_programming_workflow.py`; full suite 1499 passed, 6 skipped |
| `35efd33` | Core recognises plate and dataset requests; preview cards for every package; spatial calibration panel in Perception (EN/AR); catalog updated | `test_core_engines.py` (27), vitest 222 |
| `4435645` | Browser e2e of the preview against a real gateway; structural/thermal card shows the solver value; engine results labelled "rules, no model"; registry `smarthome.control` | `scripts/e2e/preview_e2e.cjs` (13/13), vitest 224 |

## Exact next actions (in order)

1. Breadth items still missing from the Integrated Preview:
   - runtime: hybrid/cloud mode switching (only the local profile is real);
   - voice: an end-to-end spoken loop verified with real audio through the Core;
   - multi-agent: a vertical slice the user can start from the preview (today it only lists agents);
   - Core recognisers for smart-home commands (needs a device lookup) and simulations.
2. `core.context.graph`: Core reads related works, concepts and linked researches of the current
   project from the knowledge graph as context (never as evidence).
3. CAD results viewable in the modelling workspace (mesh solids are returned but not rendered).
4. Research: claims, contradictions and hypotheses views; a fresh live run for the PDF fixes.
5. Memory workspace (temporary functional UI): inspect, correct, delete, export.
6. Answer quality with the local model (Arabic factual reliability); a groundedness check.
7. Secrets vault on a real OS keyring; semantic-memory evaluation in Arabic.

## Blockers

- Real-model planning with the local 4B model is not reliable (runs 15–18 failed). A stronger model
  needs either more local hardware or a hosted model, which needs owner authorization if paid.
- The Coordinator takes 6–8 minutes per consolidation on this CPU-only container.

## Owner decisions pending

1. Mission-scoped approval grants (documented as a future option only; not implemented, because it
   raises agent autonomy).
2. Whether to authorize a paid or stronger hosted planning model.
3. Whether approved-but-unused approvals should keep surviving a restart (today they are reloaded and
   stay usable until their original deadline).
4. Approval storage: keep in `audit.db` or move to `vector.db`.
5. Whether agent-initiated CAD exports into the workspace should need approval (today they are
   create-only writes inside the workspace; flagged by the CAD package).

## Deferred by owner

Final Orb animation, final HUD polish, smart glasses.
