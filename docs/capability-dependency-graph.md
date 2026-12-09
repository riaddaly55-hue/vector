# Capability dependency graph (new features)

**Status:** Under Review (2026-12-09). This graph shows how the directive's features
(`docs/new-feature-registry.md`) depend on each other and on capabilities that already exist
(`backend/src/vector/config/capabilities.yaml`; maturity in brackets). The registry's own `depends_on` graph is
validated in code (`vector.kernel.capabilities`: references must exist and there must be no cycles). New IDs
join it when their work starts.

```mermaid
flowchart LR
  %% existing capabilities
  shell["hud.shell [M3]"]
  i18n["hud.i18n [M3]"]
  gpol["guardian.policy [M3]"]
  gaud["guardian.audit [M3]"]
  gappr["guardian.approvals [M3]"]
  gauth["guardian.api_auth [M3]"]
  hw["kernel.hardware [M3]"]
  api["api.gateway [M3]"]
  chat["hud.conversation [M3]"]
  engines["engines: research, scicomp, simulation,\nengineering, design, geometry, programming,\ndiscovery, memory, agents, planning [M2]"]
  secrets["guardian.secrets [M1]"]
  queue["kernel.queue [M1]"]
  vision["tools.vision [M1]"]

  %% new features
  F01["F-01 Orb identity"]
  F02["F-02 Reference motion"]
  F03["F-03 Idle home"]
  F04["F-04 Pixel pipeline"]
  F05["F-05 Workspace system"]
  F06["F-06 16 workspaces"]
  F07["F-07 Voice output"]
  F08["F-08 Speech input"]
  F09["F-09 Permissions + indicators"]
  F10["F-10 Orb zoom"]
  F11["F-11 Wake word"]
  F12["F-12 Smart Home"]
  F13["F-13 Vision & Camera"]
  F14["F-14 Mobile companion"]
  F15["F-15 Productivity"]
  F16["F-16 Gestures"]
  F17["F-17 Biometrics (2nd factor)"]
  F18["F-18 Chromebook harness"]
  F20["F-20 Ambient status"]

  F04 --> F01
  F01 --> F02
  F01 --> F03
  F01 --> F10
  shell --> F03
  i18n --> F03
  F04 --> F03
  F03 --> F05
  F05 --> F06
  engines --> F06
  api --> F07
  gaud --> F07
  F09 --> F08
  F07 --> F08
  chat --> F08
  gpol --> F09
  gaud --> F09
  F08 --> F11
  F09 --> F12
  gappr --> F12
  F09 --> F13
  vision --> F13
  F13 --> F16
  F09 --> F16
  gauth --> F14
  F07 --> F14
  queue --> F15
  engines --> F15
  secrets --> F17
  F08 --> F17
  F13 --> F17
  hw --> F18
  F02 --> F18
  F07 --> F18
  F02 --> F20
  F07 -. "output level modulates motion" .-> F02
```

## Critical path for the 7 days

```
F-04 pixel pipeline ─► F-01 Orb identity ─► F-03 idle home ─► F-05 workspaces ─► F-06 workspaces (13)
                            └─► F-02 motion ─────────────────────────────────────┐
F-09 permissions ─► F-07 voice output ─► F-08 speech input                       ├─► F-18 device validation
                                                                                 ┘   (needs the Chromebook)
```

- **F-01 blocks almost everything visual.** It goes first, gated by F-04, so that every later screen is measured against the same Orb.
- **F-07 is independent of the visual chain** and can proceed in parallel.
- **F-18 is the only route to M4** for any of these features. It depends on access to the owner's device, which is outside the agent's control.
- **Blocked by unbuilt foundations:** F-17 needs `guardian.secrets` (M1), F-15 needs `kernel.queue` (M1), and F-13/F-16 need a reviewed camera policy. None of these is in the 7-day scope.
