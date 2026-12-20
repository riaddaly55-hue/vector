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

## Current phase: v1 (speed with depth)

v1 is done when the Core plans real missions with a real model, runs them across the existing
engines, verifies and reports with sources, keeps project memory, supports a full voice loop,
shows the official Orb interface, starts with one command, and is merged to `main`.

Until v1 is done:
- **No new engines or domains.** Deepen and connect what exists.
- **At most 2–3 parallel agents.** Seven parallel agents exhausted the usage limit twice.
- **Push after every verified step** (`claude/*` branch, never `main`, never force).
- Update the capability catalog at milestone ends, not after every commit.

## Non-negotiable rules

- Honest status: mocked, fixture and rule-based results are labelled; a run that has not
  finished or not been verified is never reported as passed; quote exact test numbers.
- Guardian stays the final authority: new tools get a risk class; approvals are never bypassed.
- Secrets live only in `.env` (git-ignored) or the Guardian vault — never in code, tests, logs,
  reports or commits. `scripts/scan_secrets.py` runs in CI, pre-commit and the edit hook.
- Owner-approved external model: Gemini free tier for planning (`GEMINI_API_KEY`), with
  automatic fallback to the local model. No paid service without owner approval.
- Safety boundaries for the engineering research programs (wearable suit, web-shooter): no
  weapons, launchers or high-pressure projectile devices; flight is theoretical study only.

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
