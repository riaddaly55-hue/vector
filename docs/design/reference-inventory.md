# Reference inventory

The two files in [`reference/`](reference/) are the complete, authoritative design specification. The images
attached in the design review are byte-identical to them (same MD5).

| File | Size | Content |
|---|---|---|
| `hud-dashboard-1600x900.jpg` | 1600×900 | Main dashboard (canonical screen) |
| `hud-design-sheet-1536x1024.jpg` | 1536×1024 | Design sheet: core states strip, a dashboard variant and 12 secondary screens |

Coordinates below are reference pixels (outer border, inclusive), measured from border-brightness profiles
(`scripts/visual_qa/` in the QA notes). No other original visual assets exist in the repository.

## A. Dashboard (`hud-dashboard-1600x900.jpg`)
Implemented in `frontend/src/components/shell/` and `panels/`.

| Element | Reference box | Data in the app |
|---|---|---|
| Top bar: wordmark box, profile, status, 4 icons, date, time | y 10–66 | real profile, status, clock |
| Left rail (7 icons, glass frame) | x 20–160 | navigation |
| System panel (ring + CPU/MEM/GPU bars) | 167,119–502,285 | real `/system/status` metrics (GPU "—" when no source) |
| Activity panel (30 bars) | 167,307–502,438 | real CPU history |
| Modules panel (4 rows, active row) | 167,459–502,647 | real capability maturity |
| Energy Core (3D) + instrumentation ring | centre 816,378, r≈220 | live core state (WebSocket) |
| Pedestal, floor, beams, haze | 500,620–1120,710 + stage | rendering only |
| Intelligence panel (waveform + state) | 1152,119–1557,255 | live core state |
| Tasks panel (4 rows) | 1152,272–1557,450 | real Guardian approvals |
| Knowledge graph panel | 1152,467–1562,650 | real capability graph |
| Command bar | 360,700–1255,786 | chat not built: disabled and marked |
| Dock (6 items + dot) | 240,825–1460,880 | navigation |

## B. Design sheet (`hud-design-sheet-1536x1024.jpg`)

| # | Tile | Box (x0,y0–x1,y1) | Entry point in the app | Real data / state |
|---|---|---|---|---|
| 0 | Sheet header: triangle logo, title, subtitle, tagline | 0,0–1536,45 | none (sheet branding, not an app screen) | n/a |
| 1 | Core states strip: Idle, Listening, Thinking, Speaking, Executing, Alert | 5,46–1531,156 | click the Energy Core | the real renderer, one frame per state |
| 2 | Dashboard variant | 5,163–686,493 | (same as A) | same as A |
| 3 | Multi-Model Intelligence (Models, Routing, Providers, Local Models, Settings) | 694,163–1093,312 | rail "brain", Intelligence "•••" | `router.*`, `runtime.hybrid` capabilities |
| 4 | Agent Ecosystem (Agents, Workflows, Automation, Schedules; 8 agent tiles) | 1101,164–1531,312 | dock/rail Agents, top-bar agents icon | capability behind each agent type |
| 5 | Memory Architecture (Memory, Knowledge, Projects, History, Favorites; 5 stores) | 694,318–1093,453 | dock/rail Memory, Projects | `memory.*` capabilities; no store counts exist yet |
| 6 | Task Planner (Tasks, Planner, Calendar, Reminders, Goals; checklist + plan) | 1101,319–1531,453 | Tasks "•••" | Guardian approvals (the only real tasks) |
| 7 | 3D Interactive Explanation (heart model, labels, modes, player, subjects) | 5,502–666,837 | top-bar cube icon | `explain.interactive3d` (M1): viewer not built |
| 8 | Multimodal Perception (image, detections, 5 abilities) | 674,502–1086,654 | Agents → Vision | `tools.vision`, `perception.vision_advanced` |
| 9 | Computer & Device Control (5 sections, device preview, 4 actions) | 1093,502–1531,654 | dock/rail Tools | `tools.system`, `tools.files`, `tools.web` |
| 10 | Research & Knowledge Graph (graph with labelled hubs) | 674,659–1086,837 | dock/rail Research, graph expand | real capability graph |
| 11 | Settings & Customization (theme, accent colour, core style, orb preview) | 1093,660–1531,837 | top-bar gear | real settings: accent, core quality, language |
| 12 | Cross-Platform Ecosystem (devices, 5 platforms) | 5,849–531,1011 | Settings → Integrations | `platform.cross`; the web HUD is the only built client |
| 13 | Proactive Intelligence (Proactive, Monitoring, Insights, Suggestions; 3 cards) | 539,849–1042,1011 | top-bar bell | `proactive.engine` (M1) + Guardian approvals/audit |
| 14 | System & Performance (ring, bars, history chart) | 1049,849–1531,1011 | System "•••", Activity "•••" | real metrics and CPU history |

### Content that cannot be shown truthfully
These tiles show photographic or illustrative content for features that are not built. The app shows each
screen's real frame and controls, and marks the missing part as not built, instead of shipping fabricated content:

* **Tile 7**: anatomical heart, labels, "The Human Heart" text, a 02:14 / 05:36 timeline.
* **Tile 8**: city photograph with a detection box.
* **Tile 9**: laptop photograph with a Windows desktop.
* **Tile 12**: device photographs.
* **Tile 3**: provider logos (GPT-5, Claude 4, Gemini 2.5, Llama 3). These are illustrative and third-party
  trademarks, and no providers are configured.
* **Tiles 3–6, 13**: example values (counts, task names, suggestions). Shown only in the QA fixture, never in production.
