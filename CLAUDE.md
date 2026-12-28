# V.E.C.T.O.R. — instructions for Claude Code

A personal scientific and engineering intelligence: Python/FastAPI backend (`backend/`),
React/TypeScript frontend (`frontend/`), modular monolith, local-first with hosted models through
the Model Router, every tool gated by Guardian. Tagline: THINK BEYOND THE KNOWN.

## Roles

- **Owner** — final authority on direction, budget and anything high-risk.
- **Supervisor** — a separate Claude conversation that reviews the work from GitHub and writes
  numbered directives (`SUPERVISOR DIRECTIVE #n`). It sees only what is pushed.
- **Claude Code (you)** — the implementer. Follow the current directive; when it conflicts with
  older documents, the directive wins unless it would weaken safety or Guardian.

## Current phase: SUPERVISOR DIRECTIVE #9 — finish line (owner priority)

Ready for free testing: A easy start, B voice first, C personality, D close open items, E release
candidate, F the present HUD is temporary (no polish; logic below the interface, documented in
`docs/interface-contract.md`). No new modules until done; the Earth twin pauses. Order and status:
`docs/directive-9.md`.

## Previous phase: SUPERVISOR DIRECTIVES #6/#7/#8 (owner priority)

Owner-first behaviour (#7), full systems mastery M1-M9 (#6), universal scientific research and
virtual experimentation (#8). Plan, order and the boundary note: `docs/directive-6.md`;
evidence in `docs/verification/d6/`. The safety-boundary module and the safety rules below are
unchanged: the directive's closing sentence about weapon construction blueprints is not adopted.
Phase 1 is #7 (prompts, owner settings panel, >=40 owner-prompt tests).

## Previous phase: SUPERVISOR DIRECTIVE #5 — studio quality (alongside #4)

Owner: current results are "very primitive"; match and exceed his reference videos (R1-R5 in
`docs/directive-5.md`) with ORIGINAL, GENERIC designs (no suit or helmet parts). Items A-H
(studio workspace, high-detail models, 60+ part library, PBR + Blender rendering, motion and
MuJoCo twin, FEA on detailed parts, holographic gestures, one-request end-to-end). An item
passes only with an independent-reviewer score of 4/5 or more AND every numeric minimum met;
evidence (screenshots, recordings) in `docs/verification/d5/`. WebXR/headsets are parked.
Agents: one on D4, one on D5, one on the Earth twin.

## Directive #4 — engineering capability build (continues)

Owner order, overriding the earlier "no new engines" rule: VECTOR gets general engineering
capabilities on the strongest open-source engines, integrated deeply. Capabilities 1–17: parametric
CAD (CadQuery/OpenCascade), 3D FEA (gmsh + CalculiX), structural optimization, manufacturing
(drawings, BOM, DFM, slicing), human body model (general anthropometry and ranges of motion),
multibody motion (MuJoCo), materials database, electronics/power/PCB/firmware, sensors and
telemetry, control systems, system thermal, safety and reliability, wearable-device HUD
simulation, polymer/rheology/adhesion materials science, long projects, deep research, experiment
design. Then a final integration test: one chat request runs the whole chain on a generic machine
(a small robotic arm).

**OWNER CORRECTION — capabilities only.** Do not start or pre-build any part of the owner's own
projects (suit, exoskeleton, web-shooter); the owner starts them himself with VECTOR's tools. No
project-specific templates, presets, demo projects or research reports in the product. Demos and
tests use generic engineering benchmarks and textbook cases (hinge/linkage, bracket, gearbox,
unpressurized tank, robot arm, cantilever, heat sink, buck converter, DC motor speed control,
double pendulum, RC circuits, NAFEMS-style FEA benchmarks, standard control examples). The long
projects capability ships empty, with one generic demo project.
Plan, status and order: `docs/directive-4.md`.

Standing track (every directive): **Earth digital twin** (E1 globe, E2 open-data ingestion,
E3 physical models, E4 scenarios with hindcast, E5 Core integration), run by one dedicated agent
that never blocks the main work. Each report has an "EARTH TWIN PROGRESS" section.

Rules for this phase:
- Every capability is real, verified against independent references, visible in the HUD, usable
  from chat through the Core planner, and testable in try mode. Each one ends with
  independent-reviewer and security-auditor passes and a report with WHAT TO TRY IN THE HUD.
- New tools get a Guardian risk class; solver subprocesses run sandboxed with timeouts.
- **At most 2–3 parallel agents** (one is the Earth twin agent). Seven exhausted the limit twice.
- **Push after every verified step** (`claude/*` branch, never `main`, never force). CI is manual
  (workflow_dispatch / PRs to main): run the local gates before every push.
- On a usage limit or Gemini quota: write an exact checkpoint in `docs/next-actions.md`, schedule
  the continuation for the reset time, then resume.
- Update the capability catalog at milestone ends, not after every commit.

## Non-negotiable rules

- Honest status: mocked, fixture and rule-based results are labelled; a run that has not
  finished or not been verified is never reported as passed; quote exact test numbers.
- Guardian stays the final authority: new tools get a risk class; approvals are never bypassed.
- Secrets live only in `.env` (git-ignored) or the Guardian vault — never in code, tests, logs,
  reports or commits. `scripts/scan_secrets.py` runs in CI, pre-commit and the edit hook.
- Owner-approved external model: Gemini free tier for planning (`GEMINI_API_KEY`), with
  automatic fallback to the local model. No paid service without owner approval.
- Safety boundaries (apply to every request, including the owner's own projects built with
  these tools): no weapons, launchers or high-pressure projectile devices, no restraint use;
  web-shooter work is materials research and a non-launching demonstrator only. (The owner
  removed the "flight is theoretical study only" rule on 2026-12-22: M1 covers flight design,
  simulation and build documentation. The boundary module itself is unchanged.)

## Tooling in this repository

- Skills: `vector-gates` (exact gate commands), `vector-handoff` (push, next-actions, report).
- Subagents: `independent-reviewer` (before reporting a milestone), `verifier` (gates and live
  evaluations), `security-auditor` (Guardian, secrets, providers, execution, devices).
- Hooks (`.claude/settings.json`): block force push, push to main, `reset --hard`,
  `clean -x`, recursive delete of root paths, committing or printing `.env`; scan every edited
  file for secrets and ruff-lint edited backend files.

## Where things are

- Start of every session: `docs/next-actions.md`.
- Vision and requirements: `docs/vision/` (catalog, traceability, decisions, deferred scope).
- Architecture decisions: `docs/adr/`. Verification evidence: `docs/verification/`.
- Setup: `scripts/setup.sh`; run: `cd backend && uv run vector serve` (port 8765), frontend dev
  server on 5173.
