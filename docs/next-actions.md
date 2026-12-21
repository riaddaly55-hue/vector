# Next actions, blockers and owner decisions

This page is where a new session starts. Keep it short and update it at the end of every session.
Maturity and evidence are recorded in [`vision/capability-catalog.yaml`](vision/capability-catalog.yaml),
not here. The mapping from the final vision to the catalog is in
[`vision/final-vision-traceability.md`](vision/final-vision-traceability.md).

## Checkpoint (2026-12-21, SUPERVISOR DIRECTIVE #4 — engineering capabilities)

Plan and status: [`directive-4.md`](directive-4.md). Pushed through `18b585f`.

- Caps 1 (CAD) + 7 (materials): built, in the HUD and chat, reviewed (reviewer pass with fixes,
  auditor LOW-MEDIUM), fixes pushed in `b13b799`. Report still to write.
- Cap 2 (FEA, gmsh + CalculiX): done and in the HUD/chat/planner/REST (`27f5cb0`..`18b585f`);
  benchmarks cantilever −0.78 %, plate Kt +0.79 %, modal −0.26 %, Lamé, NAFEMS LE1 −0.05 %
  ([verification](verification/d4-fea.md)). Full suite 1842 passed / 11 skipped; vitest 289.
  Live try check passed for all four Preview buttons and chat (EN cantilever, AR modal, LE1).
  Independent-reviewer and security-auditor passes running at this checkpoint; then fixes and
  the caps 1/7 + 2 report.
- Tool definitions are versioned (`forge.cad_*` 0.2.0, `forge.fea` 0.2.0,
  `earth.earthquakes` 0.2.0); `tests/test_tool_digests.py` fails when a definition changes
  without a version bump (refresh: `UPDATE_TOOL_DIGESTS=1 uv run pytest tests/test_tool_digests.py`).
- Earth twin: round 1 merged in `5754ea9` (fixes `1cebf24`); round 2 (Gutenberg–Richter
  b-value tool `earth.gutenberg_richter`, monthly completeness, matched-day anomaly) merged;
  reviews running. USGS and Open-Meteo hosts still blocked by this environment's proxy.
- Order after FEA: 3 optimization → 5 body → 6 multibody → 10 control → 8 electronics →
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
run 3 21/31 (0 wrong-verified; 21 Gemini 503s). **Target ≥ 80 % not met.** Details:
[core-model-planning](verification/core-model-planning.md#directive-2-acceptance-held-out-live-missions-2026-12-21).

## Exact next actions (in order)

1. Directive #2 completion:
   - acceptance run 4 on a day when Gemini is not overloaded, after the 08:00 UTC quota reset
     (about 110 calls), with the same 31 missions; the dataset is kept outside the repository;
   - scoring decided (owner 3b): a correct, verified answer passes with fewer steps; the
     separate "multi-engine chaining" metric covers missions needing 3+ engines;
   - live restart durability check (paused run → restart with `keepdata` → Approve & continue);
     covered by unit tests only so far;
   - safety boundary: security-auditor pass done (findings fixed, regression tests added); a
     second red-team round after the fixes is still open.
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
