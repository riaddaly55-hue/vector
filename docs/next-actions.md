# Next actions, blockers and owner decisions

This page is where a new session starts. Keep it short and update it at the end of every session.
Maturity and evidence are recorded in [`vision/capability-catalog.yaml`](vision/capability-catalog.yaml),
not here. The mapping from the final vision to the catalog is in
[`vision/final-vision-traceability.md`](vision/final-vision-traceability.md).

## Last session (2026-12-14)

| Commit | What | Verified by |
|---|---|---|
| `43c296d`–`97e85a3` | Multi-agent collaboration in the Mission Engine, workspace views | `test_missions_team.py`, browser demo |
| `9d7e8f8` | Guardian: audit approval expiry and reload, record `decided_at` | `test_lane_guardian_approvals.py` |
| `5288fb6` | Expired approvals no longer reported as refusals; real-model demo record | `test_missions_dynamic.py`, `team_e2e.cjs` 17/17 |
| `2cc8243` | Missions cut off by a restart are reconciled and audited | `test_missions_restart.py` |
| (this commit) | Memory export; semantic memory retrieval (local embeddings, ADR-0029); final-vision traceability; catalog corrections | `test_memory.py`, `test_memory_semantic.py`, `eval_semantic.py`, `test_vision_catalog.py` |

## Exact next actions (in order)

1. Semantic memory follow-ups: a larger bilingual evaluation set; Arabic-to-English recall; a
   pgvector adapter for the cloud profile (same port).
2. `core.context.results` follow-up: engines that do not yet record their results in memory
   (simulation, scientific computations, concepts, reasoning) and full-record retrieval on demand.
3. `guardian.policy.secrets`: blocked on owner decision 5 (vault master key and dependency).
4. `platform.db.queue`: durable job queue for long mission steps (SQLite first; Redis/Celery only if
   measured need).
5. Memory workspace (temporary functional UI): inspect, correct, delete, export.
6. `router.models.providers`: the local model through Core chat, with Guardian per-call approval.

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
5. Secrets vault (`guardian.policy.secrets`): it needs a new crypto dependency (`cryptography` is
   not installed) and a choice of master key: the OS keyring, a passphrase asked at start-up, or a
   key file with owner-only permissions. Today provider keys come only from env/.env as SecretStr.

## Deferred by owner

Final Orb animation, final HUD polish, smart glasses.
