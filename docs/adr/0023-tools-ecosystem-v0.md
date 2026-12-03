# ADR-0023: Tools Ecosystem v0

**Status:** Accepted (2026-12-03). Implements Phase 07 (Tools) at V0 level on Day 11.
Details: [docs/tools.md](../tools.md).

## Context
Agents (ADR-0022) could only describe what they would need. To be useful they must read
files, web pages and documents, but each of those is an injection, exfiltration or SSRF
channel. Guardian already had capabilities, risk levels, autonomy, approvals and a taint flag,
but nothing set the taint flag, and there was no execution path for tools. The machine is a
4 GB Chromebook and no paid service may be introduced.

## Decision
- **Package `vector.tools`**, layered below agents and above planning. Import contracts
  forbid it from importing the API, Core, agents, FastAPI, `subprocess`, `httpx` and provider
  adapters, and forbid agents from importing it. Implementations live in the package, never
  in the Core or in agents.
- **Registry with validated, versioned definitions** (`tool.definition.v0`). Schemas come from
  strict pydantic models; definitions are digested and immutable per version; capabilities
  must exist, risk may not be below them; duplicates and conflicts are rejected. Health is
  computed (enabled, implementation status, backend present), never assumed.
- **One pipeline in `ToolService`:** schema → scope → Guardian.authorize → (approval) →
  re-validation → Guardian.permit → bounded execution → output validation → untrusted
  envelope → taint → audit. The Guardian fingerprint includes the tool version, execution id,
  argument digest and taint, so an approval is bound to one exact call. A new
  `Guardian.permit` method consumes approvals for callers that execute themselves.
- **Taint is propagated by the service, not by callers.** Every output is untrusted; taint rows
  are written per origin scope (run, assignment, conversation, request, execution) and
  `derived_from`. A new policy rule (`tainted_action`) makes R1–R2 actions by non-user actors
  ask for approval when tainted. This only strengthens Guardian.
- **Standard library only.** HTTP via `http.client` with resolve-once, connect-to-validated-IP
  pinning and manual redirect validation; HTML via `html.parser`; DOCX via `zipfile` with
  DTD refusal and inflation limits; PDF via a minimal bounded parser that always reports
  `partial`. No new dependency.
- **Search through an owner-configured SearXNG instance only**; without one, `web.search` is
  reported unavailable. No paid search API.
- **Agents propose, never execute.** Definitions list allowed tools; the Coordinator offers
  descriptors, submits accepted proposals as `agent:<id>`, delivers results as untrusted
  evidence, and re-runs the agent on delivery. Approval-gated results are delivered after
  the user approves, executes and delivers them.
- **Persistence:** migration 0009 (definitions, settings, executions, events, taint).
  Pending approvals do not survive restarts; their executions become `expired`.

## Consequences
- Every tool call is observable (record + events + audit) and survives restarts.
- Network reads by agents always need the user's approval at default autonomy.
- PDF extraction is weak and web tools do not work behind an HTTP proxy; both are documented.
- No shell or OS command tool exists; the compute sandbox remains a later milestone.
