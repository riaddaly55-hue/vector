# ADR-0001: Modular monolith, hexagonal ports & adapters

**Status:** Accepted (2026-12-03)

## Decision
One deployable backend process (plus workers) with strict internal layers: kernel → guardian → capabilities → domain engines → orchestration → gateway. External dependencies sit behind ports with swappable adapters, so local/cloud/hybrid is configuration, not rewrite. Layering is enforced by import-linter in CI.

## Consequences
Low RAM and simple ops on the Chromebook; services can be extracted later along port boundaries.
