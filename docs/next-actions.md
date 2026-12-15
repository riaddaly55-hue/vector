# Next actions, blockers and owner decisions

This page is where a new session starts. Keep it short and update it at the end of every session.
Maturity and evidence are recorded in [`vision/capability-catalog.yaml`](vision/capability-catalog.yaml),
not here. The mapping from the final vision to the catalog is in
[`vision/final-vision-traceability.md`](vision/final-vision-traceability.md).

## Last session (2026-12-15)

| Commit | What | Verified by |
|---|---|---|
| `de16332`, `985a0e5`, `f1f6f19` | Semantic memory (ADR-0029); prior mission results in Core context with provenance | `test_memory_semantic.py`, `test_memory.py`, `eval_semantic.py` |
| `2b287fe` | Secrets vault, OS keyring master key (ADR-0030) | `test_vault.py` (in-memory keyring) |
| `5d1a842`, `7d4c73a` | Durable job queue; mission runs as jobs; interrupted missions resumable (ADR-0031) | `test_jobs.py`, `test_missions_restart.py` (incl. SIGKILL), `missions.test.tsx` |
| `913e059` | First live Core chat answer from a real local model (EN + AR) | `verification/core-chat-local-model.md`, `scripts/e2e/core_chat_live.py` |
| `44c831b` | Live research approvals with real OpenAlex/arXiv; deny/stale fixes; skipped sources kept; source browsing, evidence inspection and upload in the workspace | `verification/research-live-approval.md`, `scripts/e2e/research_live_approval.cjs`, `test_research.py`, `research.test.tsx` |
| (this commit) | Knowledge graph v0: derived projection of research records, same-project links, API, Graph tab | `adr/0032-knowledge-graph-projection.md`, `test_knowledge.py`, `research.test.tsx` |

## Exact next actions (in order)

1. Research engine follow-ups after the live approval run
   ([verification/research-live-approval.md](verification/research-live-approval.md)):
   - a fresh live run to confirm the PDF extraction fixes end to end (done offline on the same
     two arXiv papers); multi-column order and in-text small capitals remain;
   - claims, contradictions and hypotheses views in the workspace.
2. `core.context.graph`: Core reads related works, concepts and linked researches of the current
   project from the knowledge graph as context (never as evidence); project memory, missions
   and engineering analyses as further projections.
3. `core.context.results` follow-up: retrieval of the full engine record on demand (reasoning
   conclusions are now recorded as candidates linked to their reasoning record; computations,
   simulations and concepts on the owner's request).
4. Memory workspace (temporary functional UI): inspect, correct, delete, export.
5. Answer quality with the local model: hidden reasoning is now off for ordinary chat (6.7x faster
   median, same 7/8 pass on the fixed EN/AR set). Arabic factual quality of the 4B model is still
   unreliable (fabrications on reading). Next levers: a larger local model if hardware allows; a
   Core content check that flags answers not grounded in context (no such check exists yet).
6. Semantic memory follow-ups:
   - a larger bilingual evaluation set;
   - Arabic-to-English recall;
   - a pgvector adapter.
7. Secrets vault: verify on a machine with a real OS keyring; key rotation.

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

## Deferred by owner

Final Orb animation, final HUD polish, smart glasses.
