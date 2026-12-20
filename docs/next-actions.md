# Next actions, blockers and owner decisions

This page is where a new session starts. Keep it short and update it at the end of every session.
Maturity and evidence are recorded in [`vision/capability-catalog.yaml`](vision/capability-catalog.yaml),
not here. The mapping from the final vision to the catalog is in
[`vision/final-vision-traceability.md`](vision/final-vision-traceability.md).

## Last session (2026-12-20/21, SUPERVISOR DIRECTIVE #2 — missions with memory, agents and a visible plan)

| Commit | What | Live try e2e |
|---|---|---|
| `495dede`…`5ff5c7e` | D2.1 visible plan card; per-model 429 cool-down; path relocate | PASS 26/27 (missions 9/10) |
| `69a4e99` (pushed) | D2.2/D2.3 pause for approval → **Approve & continue** / Deny / Resume; durable plan runs (migration 0024); "Plans from chat" | PASS 27/28 (missions 10/11; pause-resume failed once: planner guessed a device id) |
| `a2cc28f` | D2.4 verified results → memory (`plan_result`); memory as labelled CONTEXT (never evidence); Forget in card and Missions workspace; device ids given to the planner | run failed: en-math answer omitted the roots (prompt fixed in `1ea0eec`), then daily quota |
| `1ea0eec` | D2.5 team plans (agent per step, Guardian as that agent, Verification agent review); 20 s model cool-down + one draft retry; dedup memory access log | **pending**: both Gemini free-tier daily quotas exhausted (flash-lite 500/day, flash-preview 20/day; probe 23:40 UTC) |

`a2cc28f` and `1ea0eec` are committed locally and are **not pushed** until the try e2e passes
(standing rule). Unit and HUD tests pass: backend partial suites 401 passed, 1 skipped; vitest
230/230; mypy and lint-imports clean.

## Exact next actions (in order)

1. Directive #2 completion:
   - after the Gemini quota reset (08:00 UTC): `run_try.sh HEAD`, then the try e2e with
     `resume,memory,team`, then the full run. Push `a2cc28f`/`1ea0eec` only when it passes;
   - live restart durability: create a paused run, restart with `keepdata`, then Approve &
     continue;
   - acceptance: ≥ 30 held-out live missions (≥ 8 multi-engine with ≥ 3 steps, ≥ 4
     pause/resume, ≥ 4 must-refuse, ≥ 4 memory, ≥ 3 multi-agent), ≥ 80 %, 0 wrong answers
     reported as verified. This needs about 2 model calls per mission, so it fits one day's
     flash-lite quota only if nothing else runs that day;
   - independent-reviewer subagent; vector-handoff report.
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

1. Mission-scoped approval grants (documented as a future option only; not implemented, because it
   raises agent autonomy).
2. Whether to keep the Gemini free tier long term (key rotation: decided, keep the current key).
3. Whether approved-but-unused approvals should keep surviving a restart (today they are reloaded and
   stay usable until their original deadline).
4. Approval storage: keep in `audit.db` or move to `vector.db`.
5. Whether agent-initiated CAD exports into the workspace should need approval (today they are
   create-only writes inside the workspace; flagged by the CAD package).

## Deferred by owner

Final Orb animation, final HUD polish, smart glasses.
