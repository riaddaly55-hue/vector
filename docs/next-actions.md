# Next actions, blockers and owner decisions

This page is where a new session starts. Keep it short and update it at the end of every session.
Maturity and evidence are recorded in [`vision/capability-catalog.yaml`](vision/capability-catalog.yaml),
not here. The mapping from the final vision to the catalog is in
[`vision/final-vision-traceability.md`](vision/final-vision-traceability.md).

## Last session (2026-12-20, owner try-it mode in Codespaces, before Directive #2)

Directive #1 passed review. Merged `claude/supervisor-tooling` (CLAUDE.md, hooks, subagents,
skills, scanner for the `AQ.` key format). Owner decision: keep the current Gemini key (no rotation).

| Commit | What | Verified by |
|---|---|---|
| `cfc5461` | Merge of `claude/supervisor-tooling` | CI |
| `5881f74` | `try` profile, `scripts/try.sh`, Codespaces default (`postAttachCommand`, `GEMINI_API_KEY` secret), HUD link banner | `test_config.py`; simulated codespace run |
| `d3d77db`, `582c214` | Tasks panel: **Approve** runs the held tool call once and keeps an outcome line; HUD e2e driver `scripts/e2e/try_e2e.cjs` | vitest 225/225; live run |
| `a2e6fc8` + this commit | An answer whose value does not resolve (`[n/a]`) is not verified; `docs/preview.md` (try-it mode, Try these EN/AR); verification record | `test_toolplan.py` 36/36; full suite 1568 passed, 6 skipped |

Live HUD runs in a simulated fresh codespace with real Gemini: 11/15, 14/15, 14/15 checks; missions
26/30 over three runs; the HUD approval unlocked the simulated door in both runs after the fix.
Key value found 0 times in logs and data. Details:
[`verification/core-model-planning.md#try-it-mode`](verification/core-model-planning.md#try-it-mode).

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
   - the remaining Gemini failure modes: wrong expected values in checks (ar-sim, twice),
     argument errors left after 2 repair rounds (ho-en-ode), and check values that point at a
     list index where the output is keyed by name (en-sim, 2 of 3 try-it runs); give the planner
     the output shape of each tool so such paths are right the first time;
   - feedback from the owner's own try-it sessions (`docs/preview.md#try-these`).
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
2. Whether to keep the Gemini free tier long term (key rotation: decided, keep the current key).
3. Whether approved-but-unused approvals should keep surviving a restart (today they are reloaded and
   stay usable until their original deadline).
4. Approval storage: keep in `audit.db` or move to `vector.db`.
5. Whether agent-initiated CAD exports into the workspace should need approval (today they are
   create-only writes inside the workspace; flagged by the CAD package).

## Deferred by owner

Final Orb animation, final HUD polish, smart glasses.
