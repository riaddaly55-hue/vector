# ADR-0009: Status ladders

**Status:** Accepted (2026-12-03)

## Decision
Implementation maturity M0–M5 (Spec §30) is recorded in `backend/src/vector/config/capabilities.yaml` and exposed via the API/HUD. **M4 requires CI tests and verification on the reference Chromebook.** Scientific claims use the epistemic ladder E0 speculative … E6 established, plus U unverified; an output's status is the minimum of its inputs unless verification raises it.
