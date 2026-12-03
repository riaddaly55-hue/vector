# ADR-0007: Storage layout on the reference machine

**Status:** Accepted (2026-12-03)

## Decision
Repo, venv, node_modules and the live SQLite databases stay on internal Crostini storage. The 128 GB USB drive holds models, capability packs, datasets, encrypted backups and the portable bundle.

## Rationale
The Crostini removable-drive share has unreliable locking and permission semantics for SQLite and executables.
