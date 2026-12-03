# ADR-0003: Job queue abstraction

**Status:** Accepted (2026-12-03)

## Decision
A `JobQueue` port. Local adapter: SQLite-backed (no extra daemon). Cloud adapter: Celery + Redis as in Spec §3.5.

## Rationale
Redis + Celery locally would cost ~150–300 MB on a machine with ~2.5 GB usable. Implemented on Day 18.
