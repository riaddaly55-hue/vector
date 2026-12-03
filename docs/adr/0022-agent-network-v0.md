# ADR-0022: Multi-Agent Intelligence Network v0

**Status:** Accepted (2026-12-03). Implements Phase 06 (Agent Network) at V0 level on Day 10,
before the Tools Ecosystem, as in the original roadmap. Details: [docs/agents.md](../agents.md).

## Context
Complex objectives need several kinds of analysis (evidence, theory, formulation,
requirements, code, data, planning) and an independent check. Agents must be more than
prompts with different names: each needs a declared role, capabilities, schemas, permissions
and a lifecycle. No real model has been evaluated, the machine is a Chromebook, and agents
must not gain any way to act on the system.

## Decision
- **Package `vector.agents`**, layered between `vector.core` and `vector.planning`. An import
  contract forbids Guardian, the Core, the web layer, `subprocess`, `httpx` and provider
  adapters. Models are reached only through the Router's `ModelClient`, which asks Guardian.
- **Registry is the only source of agent knowledge.** Definitions are versioned, digested and
  immutable per version; every version is persisted. Matching is by task category, so a new
  agent is used without changing the Coordinator. Enable/disable and configuration are
  user-only and persisted. Permissions beyond `model.invoke` and `memory.read` are refused.
- **Versioned protocol `agent.v0`.** Assignment and result are strict pydantic models
  (`extra="forbid"`, frozen). Results are validated against their assignment; malformed
  results are rejected, kept as `result_rejected` messages and replaced by a coordinator
  failure record. Results are insert-only; no agent can change another's output.
- **Coordinator.** Detects needed categories from the objective (EN/AR lexicon) and the
  deterministic reasoning representation; uses only those (fallback: research, labelled).
  Six strategies produce dependency edges; verification always runs last and depends on
  every specialist. Execution is dependency-ordered, `max_parallel` per run (default 2,
  cap 4) and a process-wide limit of 4; per-assignment timeout; cancellation; runs left
  running by a stopped process are marked `interrupted` at startup and can be resumed, only
  unfinished assignments run again.
- **Execution modes.** `rules` (default): deterministic behaviours that structure the
  problem and say what they cannot do. `model`: Router-mediated calls as actor
  `agent:<id>`; agents start at autonomy L1, so Guardian refuses until the user raises that
  agent's autonomy. A refusal is recorded as `refused`; there is no silent fallback. `auto`:
  model when the Router finds an eligible model, else rules, with the reason recorded.
- **Honest consolidation.** Agreement per topic, contradictions, conflicting conclusions,
  unsupported claims, missing evidence and outputs, open questions, differing assumptions.
  Disagreement is reported, never merged; consensus is never claimed.
- **Memory.** Read-only, scoped per agent category and project, filtered by run privacy;
  every access (included or withheld) is recorded. Agents never write memories.
- **Persistence.** Migration 0008: definitions, settings, runs, assignments, dependencies,
  messages, results, events, memory access.

## Consequences
- The network is inspectable end to end and survives restarts.
- Without an evaluated model, specialist output is structure, not domain expertise; every
  specialist is marked `partial`.
- Agents cannot run tools; programming proposals (read files, run tests) are proposals only.
