# Decision register

The agreed scope is the **Master Project Vision & Technical Specification v1.0** (the 37-page
PDF, kept outside the repository and never overwritten) together with the **Master Vision
Supplement** ([master-vision-supplement.md](master-vision-supplement.md)). Where two decisions
conflict, the newer explicit decision wins. This register lists every supersession and standing
decision so that no approved capability disappears silently.

| # | Date | Decision | Supersedes | Effect on the roadmap |
|---|---|---|---|---|
| D-01 | 2026-12-09 | The official Orb is the golden/orange Orb from the owner's reference images and clip. One Orb, never recoloured; no pedestal, base, floor or reflection beneath it. | v1 §20 cyan HUD and "energy orb" colour direction; the cyan reference dashboard | Cyan checks retired (Phase C Day 1.1). Orb identity is protected during acceleration. |
| D-02 | 2026-12-09 | The default home screen is black with the Orb, the clock and the date only. Every other feature appears when invoked. | v1 §20.4 always-visible dashboard | The dashboard is an invoked workspace, not the home. |
| D-03 | 2026-12-14 | The Chromebook is not the target device and not an acceptance gate. Do not optimise for it. | v1 §23 hardware strategy (Chromebook as the reference device); the registry header's "M4 requires … the reference Chromebook" | Device gates move to the future full application on capable hardware. The Chromebook P-1/P-2 harness stays as history, not as a gate. |
| D-04 | 2026-12-11 | Supertonic 3 is the approved M3 voice. It is not replaced. No silent voice switching and no fallback to browser speech or another voice. | v1 §18 open choice of TTS engine | Voice work continues on top of it: physical mic/speaker tests, Egyptian Arabic quality, wake word with mic activation, real-model end-to-end. |
| D-05 | 2026-12-14 | Orb motion passed M-1 and M-2 but the owner is **not satisfied**; M-3 (owner approval) is outstanding. Interface and animation refinement is postponed until the engines are ready. | Phase C Day 2 motion plan | `identity.orb.motion`, `identity.orb.states`, `ui.hud.final`, `ui.hud.dashboard` are scheduled *deferred*. The animation is never described as approved. |
| D-06 | 2026-12-14 | Smart glasses are deferred (translation, subtitles, minimal information; no Orb on the lenses). | — | `platform.release.glasses` scheduled *deferred*. |
| D-07 | 2026-12-14 | The full application across operating systems remains an active long-term goal. The browser client is temporary and does not replace it. | ADR-0006 (HUD in the host browser) as a final form | `platform.release.crossplatform` stays on the roadmap (*later*). |
| D-08 | 2026-12-14 | Development is organised by workstreams A–F (plus G for identity and product) and dependency waves, not by days. Progress is measured by verified, integrated capabilities, never by commits, tests, files or days. | The 20-day Alpha plan and the 7-day plan as governing schedules | [master-acceleration-roadmap.md](../roadmap/master-acceleration-roadmap.md) governs. The day plans remain as history. |
| D-09 | 2026-12-14 | The maturity scale for requirements is the supplement's §44 scale (M0 not implemented … M4 production), with separate integration, verification, performance, security and demonstration scores. | Nothing removed. The capability registry keeps its older M0–M5 scale for its 76 capabilities. | The catalog records both: registry ids per requirement, and §44 maturity per requirement. The two scales are not mixed in one figure. |
| D-10 | 2026-12-14 | Every engine must expose visible proof from the real subsystem (input, output, recording, measurements against acceptance criteria). Mockups are not proof. | — | `product.proof.visible` scheduled *now*. Every new engine milestone ships a demonstration. |
| D-11 | 2026-12-14 | Mock results are never reported as real-model verification. Fake-camera and fixture results are never reported as real-device verification. | — | `product.proof.realmodel` is M0 and scheduled *now*. Day 4 and Day 5 remain M2 (fake camera, mock model). |
| D-12 | 2026-12-14 | Visual animation is never presented as a scientific simulation; uncalibrated camera observations never yield physical measurements. | — | Enforced in the Reality and Spatial engines (solver registry; spatial levels). |
| D-13 | 2026-12-14 | Guardian governs the whole platform. New capabilities follow the shared authorization, context, tool, memory, event, error, provenance and verification contracts. | — | Shared contracts (`core.understand.spec`, `research.flow.epistemic`, `sim.core.framework`) are scheduled *now*. |
| D-14 | 2026-12-14 | No protected third-party artwork, logos, characters, trademarks or interface assets. The J.A.R.V.I.S. reference describes an experience, not assets to copy. | — | `persona.identity.original`. The excluded film-voice clone stays excluded. |
| D-15 | 2026-12-03 | Free and local first: no paid APIs or subscriptions without explicit approval. No model weights committed to Git. | — | Real-model verification uses a free local model whose weights are downloaded outside the repository. |
| D-16 | 2026-12-13 | Facial recognition and identity tracking are out of scope for the spatial phase; no biometric enrollment without permission; no biometric-only authorization of critical actions. | — | `vision.scene.faces` scheduled *later*, with consent gating. |

## Standing rules carried forward

- Never activate the camera or microphone silently; their activity is always visible.
- Gestures never authorize sensitive operations; Guardian authorizes them.
- No automatic purchases; no control of real household devices without explicit authorization.
- No medical diagnosis or treatment claims.
- No novelty claim without prior-art investigation; no "validated" claim without verification.
