# Tools Ecosystem v0

Day 11 (Phase 07). Decision record: [ADR-0023](adr/0023-tools-ecosystem-v0.md).

The tools layer gives the Core, agents and the user a bounded, auditable way to read workspace
files, read public web pages and extract documents. **Guardian decides every call.** Nothing
here runs shell commands or arbitrary operating-system operations, and registering a tool
grants no permission.

## Package `vector.tools`

| Module | Responsibility |
|---|---|
| `models.py` | `ToolDefinition` (schema `tool.definition.v0`), limits, statuses, `ToolError`, `Provenance`, argument digests |
| `base.py` | `Tool` (definition + input/output models + handler + scope + source functions), `ToolContext`, `define()` |
| `registry.py` | registration, validation, discovery, versions, enable/disable, health, agent descriptors |
| `service.py` | the pipeline: proposal → schema → scope → Guardian → execute → output validation → envelope → taint → audit; approvals, cancellation, recovery, history |
| `trust.py` | untrusted envelope, fenced wrapping, instruction-like text detection (EN/AR) |
| `workspace.py` | workspace path resolution, symlink-safe open, atomic writes with optimistic concurrency |
| `net.py` | SSRF-hardened HTTP client (stdlib `http.client`) |
| `html.py` | bounded HTML-to-text parser (stdlib `html.parser`) |
| `files.py`, `web.py`, `documents.py` | the tool implementations |
| `summarize.py` | extractive summaries; model summaries only through the Router |

Import contracts forbid `vector.tools` from importing the API, CLI, Core, agents, FastAPI,
`subprocess`, `httpx` and provider adapters; agents may not import `vector.tools`. Agents reach
tools only through the Coordinator's `ToolGateway` (the `ToolService`). No new dependency was
added; PDF and DOCX parsing use the standard library.

## Registry schema (`tool.definition.v0`)

`id` (`category.name`), `name`, `version`, `description`, `category` (file/web/document),
`input_schema` and `output_schema` (generated from strict pydantic models, extra fields
forbidden), `capabilities` (Guardian capabilities), `risk` (R0–R5, never below the
capabilities' own risk), `side_effect` (none/local_write/network_read), `timeout_s`,
`limits` (`max_output_bytes`, `max_input_bytes`), `status` (implemented/partial/planned),
`output_trust` (always `untrusted`), `documentation`, `note`, and a `digest()`.

Registration rejects: duplicate registration (409 `duplicate_registration`), a different
definition under an existing id+version (409 `version_conflict`), unknown or user-only
capabilities, risk below the capability risk, schemas that do not match the models, and input
schemas that allow extra fields (422 `invalid_definition`). Every version is persisted.

Health: `available`, `disabled` (the user turned it off) or `unavailable` (for example
`web.search` with no search backend configured, web tools when `web_tools_enabled` is false, or
a `planned` tool). A tool is `operational` only when it is enabled, implemented or partial,
and its own health check passes.

## Initial tools

| Tool | Status | Capability / risk | Notes |
|---|---|---|---|
| `file.read` | implemented | fs.read R0 | text types only, 1 MiB, line window |
| `file.write` | implemented | fs.write R1 | create or overwrite with `expected_sha256`; atomic |
| `file.list` | implemented | fs.read R0 | hidden and sensitive names excluded; symlinks not followed |
| `file.search` | implemented | fs.read R0 | literal search, ≤ 2000 files, binaries skipped |
| `file.create_directory` | implemented | fs.write R1 | |
| `file.metadata` | implemented | fs.read R0 | size, times, sha256 |
| `web.read` | implemented | net.fetch R2 | title, description, text, source reference |
| `web.extract` | implemented | net.fetch R2 | selected fields: title, description, headings, links, text |
| `web.summarize` | partial | net.fetch R2 (+ model.invoke) | extractive by default; `mode=model` only through the Router |
| `web.search` | partial | net.fetch R2 | needs an owner-configured SearXNG URL (`search_backend_url`); otherwise unavailable |
| `web.search_scholarly` | partial | net.fetch R2 | Day 12. OpenAlex or arXiv (free, key-less); only providers the owner lists in `scholarly_providers` (empty by default), otherwise unavailable |
| `web.read_document` | implemented | net.fetch R2 | Day 12. Retrieves a PDF, DOCX, TXT, Markdown or CSV by URL (≤ 10 MiB) and extracts it with the document extractor |
| `document.extract` | partial | fs.read R0 | TXT, Markdown, CSV, DOCX, PDF: complete, partial or failed as measured |
| `document.summarize` | partial | fs.read R0 | extractive, labelled with the extraction status |
| `math.*` (9 tools), `science.*` (5 tools) | implemented (Day 13) | compute.structured R0 | structured computations in a resource-limited worker; see [scientific.md](scientific.md). Grant no file, network or process capability |
| `science.simulate_ode` | implemented (Day 14) | compute.structured R0 | ODE initial-value simulation from a `simulation.ode.v0` specification (data, not code) in the same worker; see [simulation.md](simulation.md). Deliverable carries the simulation id, specification digest, final values and warnings |
| `science.evaluate_model` | implemented (Day 15) | compute.structured R0 | named algebraic definitions evaluated in dependency order for several cases (pure Python; 40-digit independent check when SymPy is installed); used by engineering analyses |
| `programming.inspect_project`, `programming.analyze_code`, `programming.diagnose`, `programming.verify` | partial (Day 16) | fs.read (directory) + programming.analysis R0 | static project model, findings, diagnosis and verification over files read through the workspace confinement (sensitive names never read, symlinks not followed); nothing executed; see [programming.md](programming.md). Deliverable carries `programming` (record id, status, `executed: false`, `reproduced: false`) |
| `programming.propose_patch`, `programming.validate_patch` | implemented (Day 16) | fs.read + programming.analysis R0 | patch proposals bound to target sha256; validation reports `stale` on any concurrent change; no project file is written |
| `design.create`, `design.update`, `design.generate`, `design.evaluate`, `design.sensitivity`, `design.optimize`, `design.verify`, `design.inspect`, `design.report` | partial (create, evaluate, sensitivity, optimize) / implemented (Day 20) | design.analysis R0 | parametric designs: every calculation is a nested `science.evaluate_model` call and every simulation a nested `science.simulate_ode` call (at most 8 nested calls per design call); values attributed to the user, a measurement or a manufacturer are user-only; see [design-engine.md](design-engine.md) |
| `geometry.create`, `geometry.update`, `geometry.check`, `geometry.export`, `geometry.inspect`, `geometry.status`, `geometry.sync`, `geometry.report` | partial (check, export) / implemented (Day 21) | geometry.analysis R0 | geometric models from a design: dimensions bound to design parameters or unknown (values are user-only); interference with its method; glTF visualisation export (not CAD, no STEP); the volume cross-check is a nested `science.evaluate_model` call; see [geometry-engine.md](geometry-engine.md) |
| `discovery.start`, `discovery.generate_hypotheses`, `discovery.investigate` | partial (Day 17) | discovery.analysis R0 | rule-based project construction and hypothesis generation; `investigate` runs a plan's computations, each a nested Guardian-checked tool call (`science.statistics`, `science.evaluate_model`, `math.equivalent`, `science.simulate_ode`, `engineering.analyze`, `programming.inspect_project`); see [discovery.md](discovery.md). Deliverable carries `discovery` (project id, hypothesis, status, evidence ids, `hypotheses_are_findings: false`, `novelty: local_only`) |
| `discovery.map_knowledge`, `discovery.find_gaps`, `discovery.evaluate_hypothesis`, `discovery.plan_investigation`, `discovery.inspect`, `discovery.report` | implemented (Day 17) | discovery.analysis R0 | read or re-plan a stored project (bounded outputs); rankings are heuristic, not probabilities |
| `discovery.understand`, `discovery.causal_analysis`, `discovery.critique` | partial / implemented (Day 18) | discovery.analysis R0 | semantic frame and draft spec (nothing stored); causal status per pair with assumptions and confounders; structured critique of a project, hypotheses or a claim. `mode` `model`/`auto` adds one Model Router call whose output is validated and labelled; rules results stand when no model is available |
| `discovery.causal_check`, `discovery.compare_hypotheses` | implemented (Day 18) | discovery.analysis R0 | confounding check (3 nested `science.statistics` + `science.evaluate_model`); comparison with discriminating tests and an optional model scan (nested `science.evaluate_model` / `science.simulate_ode`) |
| `discovery.refine_hypothesis` | implemented (Day 18) | discovery.analysis R0 | new hypothesis version with reason, diff and evidence; the old one becomes `superseded` (user-only when it was confirmed or rejected) |
| `concepts.create`, `concepts.assess`, `concepts.generate_architectures`, `concepts.evaluate` | partial (Day 19) | concepts.analysis R0 | rule-based EN/AR intake (stated vs inferred, unknowns never filled), textbook principle/technology catalogue (no figures), competing architectures; `evaluate` runs the user's models as nested Guardian-checked calls (`science.evaluate_model`, `science.simulate_ode`, `engineering.analyze`), `assess` can open a discovery project (`discovery.start`) and import research evidence; see [concept-to-reality.md](concept-to-reality.md). Deliverable carries `concept` (id, status, classification, `demonstrated: false`) |
| `concepts.decompose`, `concepts.plan_prototype`, `concepts.inspect`, `concepts.report`, `concepts.update_status` | implemented (Day 19) | concepts.analysis R0 | corrections as versions (major changes user-only); staged roadmap or "cannot be responsibly specified" (documents only; hazardous applications refused); bounded reads; 18-section report; lifecycle with user-only `rejected` / `demonstrated_in_scope` (not offered to agents) |
| `discovery.add_knowledge`, `discovery.update_status` | implemented (Day 17) | discovery.analysis R0 | `add_knowledge` is user-only; `update_status` applies the lifecycle checks, and `rejected` / `confirmed_in_scope` are user-only; neither is offered to agents |
| `programming.apply_patch` | implemented (Day 16) | fs.read + programming.analysis + fs.write (each target) R1 | **user only**, `confirm: true`; re-validates, then atomic writes with the original sha256 as the expected content; result stays `unverified`; no agent is offered it |
| `engineering.analyze`, `engineering.compare`, `engineering.inspect`, `engineering.verify` | implemented (Day 15) | engineering.analysis R0 | structured engineering analysis; calculations and simulations are **nested tool calls** (`submit(..., within=parent)`), each decided by Guardian under its own capability; see [engineering.md](engineering.md). Deliverable carries `engineering` (analysis id, status, verification, selection, missing, digest) |

## File security

* One workspace root (the first configured workspace root). The application data directory
  is denied when it sits inside the workspace.
* Paths are relative. Absolute paths, `~`, drive letters, NUL bytes and `..` are refused
  before any access; the path is resolved with `realpath` and must stay inside the root.
* Sensitive names are refused at any depth: `.ssh`, `.gnupg`, `.aws`, `.azure`, `.kube`,
  `.docker`, `.netrc`, `.npmrc`, `.pypirc`, `.git`, `.env`, `.env.*`, `*.pem`, `*.key`,
  `*.p12`, `*.pfx`, `*.keystore`, `id_rsa*`/`id_ed25519*`/`id_ecdsa*`, `credentials*`,
  `*.kdbx`, `secrets.*`, `token`, `*.token`, `cookies*` and `Login Data*` (browser stores).
  Since only the workspace is reachable, home directories and OS configuration are outside
  scope unless the owner makes one of them the workspace root.
* Reads open with `O_NOFOLLOW` and then check the opened descriptor's real path, so a path
  swapped for a symlink between check and open is detected. Only regular files are read.
* Writes: never through a symlink; a per-path lock; a temporary file opened with
  `O_EXCL|O_NOFOLLOW`, `fsync`, then `os.replace`. Overwrite requires the caller's
  `expected_sha256`, and a mismatch fails with 409 `concurrent_modification` and the current
  hash. Text suffixes only. Content that contains a credential (detected by the logging
  redactor) is refused and never stored.
* Size limits: 1 MiB per read or write; listing and search are bounded.

## Web security

* `http(s)` only; HTTPS required; no embedded credentials; ports 80/443 only.
* Every host is resolved once and **every** address must be public: loopback, private,
  link-local (including 169.254.169.254), CGNAT, multicast, reserved, unspecified and
  IPv4-mapped private addresses are blocked; `localhost`, `*.local`, `*.internal` are refused.
* The connection is made to the validated address (TLS still verifies the host name through
  SNI), so a second DNS answer cannot redirect it (DNS rebinding).
* Redirects are followed manually (at most 5) and each target is validated again.
* Limits: 2 MB body (larger bodies are truncated and marked), 15 s overall deadline,
  `Accept-Encoding: identity` (compressed bodies are refused), text content types only.
* Failures are structured: `invalid_url`, `https_required`, `port_not_allowed`,
  `blocked_address`, `dns_failure`, `too_many_redirects`, `http_error`, `timeout`,
  `tls_error`, `malformed_response`, `unsupported_content_type`, `unsupported_encoding`,
  `unreachable`, `host_not_allowed` (strict allowlist), and the proxy codes below.
* Results keep the requested URL, final URL, redirect chain, retrieval timestamp, content
  type, size and sha256. Summaries are separate objects marked `generated: true` with a
  label, never mixed with retrieved text.
* The only exception to the address rules is a host the owner configures explicitly (the
  search backend). Web tools do not use an HTTP proxy (V0 limitation).

## Documents

| Format | Extraction | Status reported |
|---|---|---|
| TXT | full text | complete (or partial when cut at the character limit) |
| Markdown | full text; `#` headings become sections | complete / partial |
| CSV | header, row and column counts, 20-row sample | complete only when every row is in the sample |
| DOCX | paragraph text, heading/Title styles as sections, core properties | complete; warnings for images and tables |
| PDF | Day 12 bounded parser (`tools/pdf.py`): indirect objects and compressed object streams, page tree with inherited resources, Flate streams, literal and hex strings, ToUnicode CMaps (bfchar/bfrange), Tj/TJ/'/" operators, per-page sections and page offsets, Info metadata | **complete** only when every page yielded text and nothing was undecoded, skipped or over budget; otherwise **partial** (with the reason) or **failed** (encrypted, no text: scans need OCR, which is not available) |

Bounds: 10 MiB file, 40 MiB total decompression, 2000 zip entries or PDF streams. XML with
`DOCTYPE`/`ENTITY` is refused. A document is never described as fully analysed when the
extraction was partial.

## Untrusted content

Every tool output is untrusted. The service, not the caller, does this:

1. The result is wrapped in an envelope `{trust: "untrusted", provenance, suspicious_instructions, output}`.
   Provenance records the source kind (web/document/file/tool), reference, retrieval time,
   tool, execution id and content digest.
2. Instruction-like text ("ignore previous instructions", "grant permission", Arabic
   equivalents) is flagged; it is reported, never obeyed.
3. A taint row is written for the run, assignment, conversation and request the call came
   from, and for the execution itself.
4. Any later proposal from the same scope, or that declares `derived_from` an earlier
   execution, is tainted automatically. Guardian policy rule `tainted_action` then requires
   approval for any R1–R2 action by a non-user actor (R3+ was already approval-gated or
   refused).
5. When results are given to an agent or a model they are fenced as
   `<<<UNTRUSTED CONTENT …>>> … END UNTRUSTED CONTENT>>>` with a note that the content is not
   an instruction; the fence marker cannot be forged from inside the content. Agent findings
   built from tool results carry the epistemic label `external_untrusted`.

### Other input channels (Day 12)

Tool outputs are not the only external content. Since Day 12:

* **Chat input** is segmented by `kernel/content.py`. The user's own words stay trusted
  instructions; material the message *carries* is untrusted data: fenced blocks (pasted),
  `<document|quote|pasted|email|webpage>` tags (imported or quoted), `>` block quotes and
  quotations of 160 characters or more. Short quoted phrases ("find papers on
  \"solid-state batteries\"") are not treated as external. Core marks those segments
  (`<<<QUOTED CONTENT kind=… container=…>>>`) before the text reaches a model, the context
  manifest lists them, and understanding records instruction-like text found inside them
  as data (`instruction_like_in_untrusted`).
* An agent run whose objective carries such material taints its run scope (`user_quoted`),
  so later tool proposals in that run need approval under `tainted_action`.
* **Research uploads** and quoted material in a research question taint the research scope
  (`uploaded_document`, `user_quoted`) through `ToolService.mark_untrusted`; the taint is
  stored in `content_taint` and honoured by the same rule.

## Proxy (Day 12.5)

Web tools connect directly unless the owner configures a proxy (`tools/proxy.py`).

| Setting | Meaning |
|---|---|
| `web_proxy_url` | `http://host:port` of the proxy (no credentials, no path). `https://` proxies are refused |
| `web_proxy_from_env` | opt in to the standard `HTTPS_PROXY` / `HTTP_PROXY` / `NO_PROXY` variables (ignored otherwise) |
| `VECTOR_WEB_PROXY_USERNAME`, `VECTOR_WEB_PROXY_PASSWORD` | Basic credentials, environment or `.env` only (never profile YAML or the URL); held as secrets |
| `web_proxy_no_proxy` | hosts, domain suffixes, IPs or CIDR ranges that bypass the proxy |
| `web_proxy_remote_dns` | let the proxy resolve names when this machine cannot (off by default; see assumptions) |
| `web_proxy_ca_file` | extra CA bundle, e.g. for a TLS-inspecting proxy the owner trusts |

**Architecture.** `WebClient.fetch` validates the URL (and later every redirect hop) first,
then `route()` chooses `direct` or `proxy`. Through the proxy, the client opens a raw
`CONNECT host:443` tunnel (`open_tunnel`), checks the proxy's answer (200 → tunnel; 407 →
`proxy_auth_required`/`proxy_auth_failed`; other → `proxy_refused`; garbage, early data or
oversized headers → `proxy_error`; no answer → `proxy_timeout`; no connection →
`proxy_unreachable`), then negotiates TLS **end-to-end with the destination**, verifying its
certificate against the destination host name. Plain HTTP (only where the policy allows it)
uses the same tunnel. The request time limit covers the proxy handshake; size, type and
encoding limits are unchanged. Results carry `via_proxy`.

**Guarantees (unchanged by the proxy):** http(s) only; HTTPS required by default; ports
80/443; no embedded credentials; IP literals must be public (loopback, private, link-local,
CGNAT, metadata `169.254.169.254`, IPv4-mapped forms all blocked); internal names
(`localhost`, `.local`, `.internal`) blocked; numeric or hex host names (`2130706433`,
`0x7f.1`, `127.1`) blocked; when local DNS works, every resolved address must be public;
every redirect hop is validated before anything is sent; destinations with non-public
addresses (owner-allowed hosts such as a local SearXNG) and `NO_PROXY` hosts never go through
the proxy; blocked requests never reach the proxy; content stays untrusted with provenance and
taint.

**Assumptions.** The proxy is a trusted, owner-configured component: it sees destination host
names, and a TLS-inspecting proxy (with `web_proxy_ca_file`) can read the traffic. With
`web_proxy_remote_dns` the proxy chooses the final address, so DNS-rebinding protection then
depends on the proxy refusing private, loopback and metadata destinations itself; the local
checks above still apply to everything visible locally. `connect_by_address` (CONNECT to the
locally validated IP) keeps rebinding protection but only works with proxies that accept IP
destinations. Cancellation returns at once; the blocked socket is closed by its timeout.

**Strict host allowlist** (`web_only_hosts`, Day 12.5). Optional and off by default. When set,
the WebClient admits only `https://<listed host>` on port 443 for every URL and every redirect
hop; anything else fails with `host_not_allowed` (or `https_required`/`port_not_allowed`)
inside `validate`, before DNS and before any proxy connection. Matching is exact after
canonicalisation (`kernel/hosts.py`: ASCII letters, digits and hyphens only, lower case,
trailing dot removed): no subdomains, parent domains or suffixes, no IP literals in any
notation, no IDN or percent-encoded look-alikes, no URL credentials. Owner exceptions
(`allowed_hosts`) do not widen it. All other protections (TLS verification, address checks
including private resolution of a listed host, size and type limits, untrusted content) still
apply. The research acquisition step skips candidates outside the list without proposing them
and reports them as `skipped` (`host_not_allowed`) in the acquire stage. The live validation
command uses it with `api.openalex.org`, `export.arxiv.org` and `arxiv.org`.

**Credentials** are only sent in `Proxy-Authorization` on the CONNECT request. They are never
in a URL, log line, exception, `repr` or API response; anything echoed by the proxy is redacted
(`***`). Startup logs show `ProxyConfig.describe()` (host, port, flags) only.

## Guardian pipeline

```
proposal → schema validation → scope (paths/hosts) → Guardian.authorize
   ├ deny  → refused (audited)
   ├ ask   → awaiting_approval (approval id, bound to the request fingerprint)
   └ allow → re-validate → Guardian.permit → execute (semaphore, timeout, cancel)
             → output validation and size limit → envelope + taint → audit → result
```

* The Guardian request fingerprint covers the tool id and version, capabilities, risk, the
  execution id, the argument digest and the taint flag. An approval is single-use, bound to
  that fingerprint and actor, and cannot authorise another execution or changed arguments.
* Before running an approved execution the service checks again that the tool version, the
  argument digest and the resolved scope are unchanged (`tool_changed`, `arguments_changed`,
  `scope_changed`), then calls `Guardian.permit`, which consumes the approval.
* Agents start at autonomy L1: R0 reads run, R1 writes run unless tainted, R2 network reads
  need the user's approval. The evolution engine is refused outright.
* Approvals are durable (Day 12): Guardian stores every approval transition in the
  `guardian_approval` table of the audit database. After a restart a pending or approved
  approval is still valid until its expiry, so an execution waiting for it stays
  `awaiting_approval` and can be executed once approved. Expired approvals expire the
  execution; a stored approval whose fingerprint no longer matches is marked expired.
* Every proposal, decision, approval, refusal and execution is audited with ids and digests
  only, never with file contents, arguments or fetched text.

## Execution control

States: `proposed`, `awaiting_approval`, `running`, `completed`, `failed`, `refused`,
`timed_out`, `cancelled`, `expired`, `interrupted`. At most 2 concurrent calls (cap 4),
per-tool timeout, output size limit, cancellation by the user, idempotency keys
(same key with different arguments: 409), maximum RSS sampled before and after each call.
At startup, `running` records become `interrupted`; waiting records keep waiting while their
approval is pending or approved, and become `expired` otherwise.

## Agents

* Agent definitions list the tools they may propose (research: web and document tools;
  programming: read-only file tools; and so on). The Coordinator gives each assignment the
  descriptors of those tools: id, version, input schema, required permissions, risk, side
  effect, availability and restrictions.
* Agents return `Proposal(tool_id, arguments)`. A proposal for a tool the assignment was
  not offered is rejected (`tool_proposal_rejected`). Accepted proposals are submitted as
  actor `agent:<id>`, with the run and assignment as origin, at most 3 per assignment.
* Results that finish immediately are delivered as `tool_result` messages and the agent runs
  once more with them. Results that need approval are listed in the run report; after the
  user approves and executes, `POST /agents/runs/{run}/tool-results/{execution}` delivers the
  result to a follow-up assignment of the same agent and verification runs again. Superseded
  assignments are listed in the report.

* Day 13: the mathematics, scientific, data-analysis agents are offered the computation
  tools. When an assignment is offered a `math.*`/`science.*` tool and its objective parses
  into a valid structured request (English or Arabic), the agent proposes it; the result
  becomes a finding with epistemic `computed` that names the computation id and its
  verification status. The verification agent flags computed results whose status is
  `computed` or `not_verified` (verdict `needs_review`).
* Day 14: the same agents are offered `science.simulate_ode`. Objectives that state a
  simulation explicitly (derivatives, initial values, parameters, span) become a
  specification proposed as a tool call; the finding names the simulation id, specification
  digest and verification status, and states that a simulation cannot establish that its
  assumptions represent reality. The verification agent flags simulations that are not
  `numerically_verified`.
* Day 15: the engineering agent is offered `engineering.analyze`, `engineering.inspect` and
  `engineering.verify`. A request for a built-in template (English or Arabic) becomes a
  specification proposed to `engineering.analyze`; the finding names the analysis id, status,
  selection and verification status, and the feasibility statement is added as an uncertainty.
  The verification agent flags every finding that relies on an engineering analysis
  (`needs_review`).
* Day 16: the programming agent is offered the six programming analysis tools (not
  `programming.apply_patch`). Tracebacks, error lines, defect reports and structure, quality
  or verification requests (English or Arabic) become proposals; findings state "static only,
  not executed or reproduced" with the record id, and the verification agent flags them
  (`needs_review`).
* Day 17: the scientific agent is offered the discovery tools except `discovery.add_knowledge`
  and `discovery.update_status`. A discovery request (EN/AR) becomes a `discovery.start`
  proposal with a drafted specification holding only the objective and question; findings say
  that hypotheses are proposals and gaps are local, and the verification agent flags them
  (`needs_review`).
* Day 18: the scientific agent is also offered the six reasoning tools; the Scientific Critic
  agent is offered `discovery.critique`, `discovery.causal_analysis` and
  `discovery.compare_hypotheses` and proposes `discovery.critique` (rules mode) for objectives
  that assert causation, certainty or novelty. 58 tools were registered after Day 18.
* Day 19: the engineering agent is offered the concept tools except `concepts.update_status`
  and proposes `concepts.create` for concept requests (EN/AR); the scientific agent is offered
  `concepts.assess`, `concepts.inspect` and `concepts.report`. 67 tools were registered after
  Day 19.
* Day 19.1: `concepts.assist` (model proposals, user-only apply) and `concepts.research`
  (research tasks; start is user-only) are added and offered to the engineering agent. Nested
  calls are bounded: depth 3 and 40 children per parent (`nesting_limit`, 429) and no tool may
  appear twice in its own chain (`recursive_call`, 409). 69 tools were registered after Day 19.1.
* Day 20: the nine `design.*` tools (capability `design.analysis`, R0) are added; the
  engineering agent is offered all nine, the scientific agent `design.inspect` and
  `design.report`. 78 tools were registered after Day 20.
* Day 21: the eight `geometry.*` tools (capability `geometry.analysis`, R0) are added and
  offered to the engineering agent. 86 tools are registered in total.

## Persistence (migration 0009)

`tool_definition` (all versions), `tool_setting` (enabled), `tool_execution` (request,
arguments, digest, status, Guardian decision, approval id, result envelope, provenance,
error, metrics, taint sources, origin), `tool_event` (per-execution history) and
`tool_taint` (scope → execution). Arguments of refused proposals are withheld. Credentials
are refused before storage.

## API (`/api/v1`, token required)

| Method | Path | Purpose |
|---|---|---|
| GET | `/tools` | definitions, health, `execution_enabled`, `max_concurrent` |
| GET | `/tools/health` | per-tool health |
| GET | `/tools/{tool_id}` | definition, versions, health |
| GET | `/tools/executions` | history (no arguments or results) |
| GET | `/tools/executions/{id}` | record and events |
| POST | `/tools/proposals` | submit a proposal as the user (full pipeline) |
| POST | `/tools/executions/{id}/execute` | run an execution after approving it via `/guardian/approvals/{id}` |
| POST | `/tools/executions/{id}/cancel` | cancel |
| PATCH | `/tools/{tool_id}/enabled` | enable/disable (needs `admin_actions_enabled`; audited) |
| POST | `/agents/runs/{run}/tool-results/{execution}` | deliver a finished result to the run |

`tools_enabled: false` (the preview profile) disables proposals and execution; reading stays
available. There is no endpoint that runs a tool outside the pipeline.

## Limitations

* General web search (`web.search`) still needs a self-hosted SearXNG instance; none is
  bundled, so it is unavailable by default. Day 12 added free, key-less scholarly search
  (OpenAlex, arXiv) as an opt-in alternative for research; it is off until the owner lists
  the providers. No paid search API is used. Neither has been called against the real
  services: tests use a local mock server.
* PDF: no OCR, no images, no simple-font `/Differences` encodings or Type3 fonts, no
  layout reconstruction (text order follows content streams). Such files are reported
  partial or failed, never complete. DOCX tables and images are not extracted.
* Proxy support (Day 12.5) is `http://` proxies with CONNECT only: no TLS to the proxy, no
  SOCKS, no PAC files, Basic authentication only. With `web_proxy_remote_dns`, rebinding
  protection relies on the proxy (see "Proxy"). Offline-tested against a local mock proxy.
* Model summaries need a routable model; none is configured, so `mode=model` fails with
  `no_model`. Tests use mock providers only.
* Nothing has been measured on the reference Chromebook.
