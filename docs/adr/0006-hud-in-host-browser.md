# ADR-0006: HUD delivery

**Status:** Accepted (2026-12-03)

## Decision
The backend serves the built HUD; the user opens it in ChromeOS Chrome (GPU acceleration, memory outside the Linux VM). PWA first, Tauri desktop later. The Energy Core has quality tiers; Day 1 ships the static CSS tier.
