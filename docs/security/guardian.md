# Guardian security model (Day 1 foundation)

*Capability ≠ permission.* The tool layer describes what can be done; only the Guardian decides
what may be done; only the user can raise autonomy or approve high-risk actions.

## Components (`backend/src/vector/guardian/`)
| Module | Responsibility |
|---|---|
| `models.py` | Actors, risk tiers R0–R5, autonomy L0–L3, fail-closed capability catalogue |
| `policy.py` | Pure, ordered policy rules → allow / deny / ask |
| `guardian.py` | Enforcement point: `authorize`, `execute`, approvals, autonomy changes |
| `audit.py` | Append-only, hash-chained audit log (separate SQLite file, triggers block UPDATE/DELETE) |

## Policy rules (first match wins)
1. Unknown capability → **deny**. Effective risk = max(declared, catalogue minimum).
2. `fs.*` requires a path scope inside a workspace root (symlinks and `..` resolved) → else **deny**.
3. Evolution engine: anything above R1 or any user-only capability → **deny**.
4. User-only capabilities (`secrets.read`, `guardian.modify`, `money.spend`, `system.config`) by a non-user → **deny**.
5. R4/R5 → **ask** (always, for everyone including the user).
5b. Tainted request (derived from untrusted content) by a non-user actor at R1–R2 → **ask** (rule `tainted_action`, Day 11).
6. R3 (execution): tainted input → **ask**; sandboxed and autonomy L3 → allow; otherwise **ask**.
7. R0–R2: allowed up to the actor's autonomy ceiling (L0→R0, L1→R1, L2→R2), else **ask**.

## Approvals
Created on **ask**; visible in the HUD; resolvable only by the user (API-token holder).
An approval is bound to the exact request fingerprint and actor, expires after 15 min, and is single-use.

## Audit
Every decision, approval, consumption, execution result and autonomy change is recorded with
secret redaction. `GET /api/v1/guardian/audit/verify` and `vector doctor` detect edits, deletions
and reordering.

## Known gaps (tracked)
- Secrets vault (Day 4), sandbox (Day 13–15), taint for inputs other than tool results (uploads, chat). Tool results are tainted automatically since Day 11 ([tools](../tools.md)).
- Approvals are durable since Day 12 (`guardian_approval` table in the audit database, `guardian/approvals.py`): every transition (created, approved, denied, expired, used) is written; on start-up pending and approved approvals are reloaded and expired ones marked expired. Autonomy grants are still in memory (a restart clears them, the fail-safe direction).
- An attacker with write access to the data directory can rewrite the whole chain; off-device
  anchoring of the latest hash is planned with sync (Phase 16).
