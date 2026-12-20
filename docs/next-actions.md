# Next actions, blockers and owner decisions

This page is where a new session starts. Keep it short and update it at the end of every session.
Maturity and evidence are recorded in [`vision/capability-catalog.yaml`](vision/capability-catalog.yaml),
not here. The mapping from the final vision to the catalog is in
[`vision/final-vision-traceability.md`](vision/final-vision-traceability.md).

## Last session (2026-12-20, Supervisor directive #1: hosted planning model + real Core planning)

Owner decision: use the free Gemini API for Core planning (free-tier data may be used by Google).
The key lives only in the git-ignored `backend/.env`. **It was pasted in chat; rotate it after this
milestone.**

| Commit | What | Verified by |
|---|---|---|
| `899130a` | Gemini provider in the Model Router (OpenAI-compatible endpoint): catalog, health, quota/429 handling (daily → not retryable, per-minute → retry-after), `owner_free_tier` cost class (no budget hold, cost 0), fallback to local, Guardian `model.invoke_external` audit | `test_gemini.py` (17), CI green |
| `e64ec81` | Core model planning: `core.toolplan.v1` plans validated against the tool registry, executed through the tool service and Guardian, verified against real outputs; rule recognisers stay the fast path | `test_toolplan.py`, CI green |
| `62c53b8` | Resolved-argument validation, check repair that cannot break completed steps, `core_planning_timeout_s` | `test_toolplan.py` (29) |
| `a2bc559` | Checks cannot be fitted to outputs after they are seen; planner asked once per request; `core_planning_thinking` | `test_toolplan.py` (34) |
| this commit | Live acceptance, docs, catalog | [`verification/core-model-planning.md`](verification/core-model-planning.md) |

Live acceptance with real Gemini calls, final rules: **9/10** EN/AR missions in each of two
runs and **3/4** held-out in each of two (24/28). An earlier 10/10 was partly earned by repairs
that fitted checks to the observed outputs; that loophole is closed (`a2bc559`). No wrong answer
was reported as verified. Compare: the local 4B model had 1 non-reproducible success in runs 5–18.

## Exact next actions (in order)

1. Core planning depth (this milestone passed; still Core, no new engines):
   - approval pause/resume inside a tool plan (today a step awaiting approval ends the plan
     `blocked`);
   - turn a validated tool plan into a durable mission, so long plans survive restarts;
   - show the plan, its steps, checks and "planned by" in the chat UI (today it is text plus
     events);
   - a larger held-out mission set (≥ 30, written by someone other than the prompt tuner),
     including missions that need approval and missions that must be refused;
   - local fallback for planning: works live (routing, reporting) and 1 of 2 missions was verified
     with `core_planning_thinking=false`, but takes about 5 minutes per mission and writes weak
     checks. Next: a smaller catalogue prompt (only tools relevant to the request) to cut the
     ~5k-token prompt, and declare the local model with ≥ 4k output in its catalogue entry;
   - the remaining Gemini failure modes: wrong expected values in checks (ar-sim, twice) and
     argument errors left after 2 repair rounds (ho-en-ode).
2. Breadth items still missing from the Integrated Preview:
   - runtime: hybrid/cloud mode switching (only the local profile is real);
   - voice: an end-to-end spoken loop verified with real audio through the Core;
   - multi-agent: a vertical slice the user can start from the preview (today it only lists agents);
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
2. Rotate the Gemini key (it was pasted in chat), and decide whether to keep the free tier long term.
3. Whether approved-but-unused approvals should keep surviving a restart (today they are reloaded and
   stay usable until their original deadline).
4. Approval storage: keep in `audit.db` or move to `vector.db`.
5. Whether agent-initiated CAD exports into the workspace should need approval (today they are
   create-only writes inside the workspace; flagged by the CAD package).

## Deferred by owner

Final Orb animation, final HUD polish, smart glasses.
