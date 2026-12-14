# Final Master Vision v1.0 → requirement catalog

The Final Master Vision (v1.0, 2026-12-14) consolidates the earlier vision (v1) and its supplement. It is
the authoritative baseline. It is not kept in the repository; the owner supplied it as a PDF.

Requirements are not duplicated here. Each section maps to the catalog groups in
[`capability-catalog.yaml`](capability-catalog.yaml), which holds per-requirement maturity, evidence,
gaps and schedule; the figures are generated in [`capability-catalog.md`](capability-catalog.md).
Requirements are compared to the existing catalog when this mapping is written. A requirement the
catalog lacks is added to it (or widened) and cites `final §NN`.

| Final vision section | Catalog groups | Notes |
|---|---|---|
| 01 Identity, mission & philosophy | `persona.identity`, `product.proof` | |
| 02 Product experience & users | `core.understand`, `missions.engine`, `product.proof` | "Truthful interaction": live vs fixture labelling, enforced per workspace |
| 03 Unified intelligence architecture | `core.understand`, `core.context`, `core.reason`, `core.plan`, `core.exec`, `core.verify` | |
| 04 Platform architecture | `platform.arch`, `platform.db`, `runtime.modes`, `runtime.sync` | |
| 05 Model router | `router.models`, `router.local` | Hosted models stay off without the owner's authorization |
| 06 Memory & knowledge | `memory.store`, `memory.semantic` | **Export** added to `memory.store.control`; **semantic retrieval** (local embeddings, ADR-0029) raises `memory.semantic.vectors` to M2 (`final §06`) |
| 07 Multi-agent network & mission engine | `agents.net`, `missions.engine`, `core.exec` | |
| 08 Tools & integrations | `tools.web`, `tools.files`, `tools.system`, `tools.registry`, `tools.vision`, `integrations.adapters` | |
| 09 Research engine | `research.flow` | |
| 10 Scientific computing & mathematics | `scicomp.ops` | |
| 11 Discovery engine | `discovery.flow` | |
| 12 Reality engine: CAD & 3D | `cad.geometry`, `reality.model` | |
| 13 Realistic modeling, simulation & visualization | `reality.render`, `reality.model` | |
| 14 Simulation engine | `sim.core`, `sim.domains` | |
| 15 Scientific & engineering invention | `invention.flow`, `engineering.analysis`, `engineering.outputs` | |
| 16 Earth digital twin | `earth.twin` | Long-term; never claimed beyond validated subsystems |
| 17 Programming intelligence | `programming.dev`, `programming.repo` | |
| 18 Voice intelligence | `voice.io` | Supertonic 3 M3 is the only voice |
| 19 Vision intelligence | `vision.scene`, `tools.vision` | |
| 20 Gesture intelligence | `gesture.hands` | |
| 21 Spatial intelligence & body-tracked AR | `spatial.geo`, `arbody.track` | |
| 22 Smart home & lifestyle | `smarthome.devices`, `lifestyle.tools` | No automatic purchases; device control needs authorization |
| 23 Guardian | `guardian.policy` | |
| 24 Evolution engine | `evolution.engine` | |
| 25 Runtime, deployment & synchronization | `runtime.modes`, `runtime.hw`, `runtime.sync` | |
| 26 Applications & future devices | `platform.release` | Smart glasses deferred (`platform.release.glasses`) |
| 27 Official visual identity & interface | `identity.orb`, `ui.home`, `ui.hud` | Final animation and HUD polish deferred until the engines are unified |
| 28 Integrated mission experience | `missions.engine`, `core.exec`, `agents.net` | |
| 29 Quality, verification & metrics | `product.proof`, `evolution.engine` | Maturity scale M0–M4 is the catalog's `m` field |
| 30 Accelerated development strategy | — | Process: parallel lanes in worktrees, owned files, shared contracts |
| 31 Current status & known gaps | — | Live state: [`../current-project-state.md`](../current-project-state.md), [`../next-actions.md`](../next-actions.md) |
| 32 Definition of done & governance | — | Catalog fields (evidence, gap) plus `docs/verification/` records |
| 33 Official project statement | — | |
