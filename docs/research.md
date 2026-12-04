# Research Engine v0 (Day 12, Phase 08)

`vector.research` turns a research question into a traceable, evidence-oriented workflow.
It is a separate package between Core and the agent network (import-linter layer); Core does
not contain the workflow. It reaches the network only through the tool service, models only
through the Model Router, and both are decided by Guardian. ADR: [0024](adr/0024-research-engine-v0.md).

> **Status: M2 (started), offline-tested** (adapters and extractor also checked once against live
> public OpenAlex/arXiv data). Every source in the tests is a synthetic
> fixture served by a local mock server. No real scholarly provider, website or model has been
> contacted, and nothing produced by the tests is a research result.

## Package layout

| Module | Responsibility |
|---|---|
| `question.py` | understanding: question type, domain, concepts, time, geography, evidence types, assumptions, missing information, report format (EN, AR, mixed) |
| `scope.py` | scope (depth, included/excluded, source budget) and sub-questions (templates per type, in the question's language) |
| `plan.py` | research plan and source categories with provider availability |
| `sources.py` | provider-independent discovery interface and adapters |
| `acquisition.py` | retrieval through tools, uploads, ingestion with provenance |
| `evidence.py` | document analysis, evidence extraction, evidence classification |
| `quality.py` | source-quality criteria and a qualitative tier (no numeric score) |
| `compare.py` | comparison, contradictions, verification status, claim grouping |
| `gaps.py` | research gaps and follow-ups |
| `hypotheses.py` | labelled, justified hypotheses |
| `interpret.py` | optional model interpretation (Router, `agent:scientific`) with validation |
| `report.py` | citations, cited report (JSON + Markdown), traceability check |
| `engine.py` | `ResearchEngine`: runs and persists all stages; continuation, uploads, user verdicts, recovery |

## Workflow and stage outputs

Each run stores one `research_stage` row per stage with a status (`completed`, `partial`,
`blocked`, `unavailable`, `skipped`, `refused`, `failed`) and a structured JSON output:

| # | Stage | Output |
|---|---|---|
| 1 | `receive` | original question, content-trust summary, continuation flag, project knowledge (memory, context only) |
| 2 | `understand` | `research.spec.v0` (question kept verbatim; never rewritten) |
| 3 | `scope` | depth, max sources, included/excluded, notes |
| 4 | `subquestions` | sub-questions with matching terms |
| 5 | `plan` | `research.plan.v0` steps |
| 6 | `source_categories` | categories, relevant evidence types, provider availability with reasons |
| 7 | `discover` | per provider: status, detail, execution and approval ids, candidates |
| 8 | `acquire` | acquired, reused, pending (with approval ids), failed; per document: format, extraction status, warnings, sha256, retrieval time, trust |
| 9 | `extract` | evidence count per source, method |
| 10 | `classify` | evidence-type counts, source-quality tiers |
| — | `agents` | agent responsibilities; Coordinator review (run id, assignments, consolidation) |
| — | `interpret` | model interpretation (mode `model` only) or why it was not used |
| 11 | `compare` | pairwise comparisons, relations |
| 12 | `contradictions` | contradictions with both sides and explanations |
| 13 | `gaps` | gaps with follow-ups |
| 14 | `hypotheses` | labelled hypotheses |
| 15 | `report` | title, completeness |
| 16 | `traceability` | links checked, failures, `traceable` |
| — | `memory` | what was stored, under which policy |

Run status: `completed`, `completed_with_gaps` (report produced, something incomplete),
`awaiting_approval` (retrievals or searches wait for the user), `failed`, `interrupted`.
Runs are immutable; **continuing** a research creates a new run that reuses the first run's
specification verbatim, reuses everything already acquired and picks up retrievals the user
approved in between. A continuation without options keeps the previous run's options.

## Question understanding

Rules only (no model): question type (comparison, effect, mechanism, quantitative,
state of knowledge, definition, general), domain from 13 lexicons, concepts from EN/AR
patterns, time window (`since 2018`, `2015–2020`, `منذ 2018`, recency words), geography,
required evidence types, report format, assumptions and **missing information** (a question
with fewer than three content terms gets a blocking entry; nothing is filled in by guessing).
Quoted, pasted or imported material inside the question is excluded from understanding and
marks the research scope untrusted (see Trust).

## Source discovery

`SourceProvider` (`availability(ctx)`, `async discover(ctx)`), adapters:

| Provider | Category | Available when |
|---|---|---|
| `user_documents` | user documents | always (lists this research's uploads) |
| `project_sources` | earlier project sources | the research belongs to a project (same project only) |
| `openalex`, `arxiv` | scholarly literature | the owner lists them in `scholarly_providers` (empty by default) |
| `searxng` | web | the owner sets `search_backend_url` (self-hosted SearXNG) |

An adapter existing does not make a provider available: availability comes from tool health
and configuration, and unavailable providers are reported with the reason in the
`source_categories` and `discover` outputs, the gaps (`source_coverage`) and the report.
No paid search API exists in the code. Every search and retrieval is a tool call as
`agent:research`; at autonomy L1 network reads need the user's approval.

## Documents

Retrieval uses `web.read` (HTML) or `web.read_document` (PDF, DOCX, TXT, Markdown, CSV by
URL); uploads use the same extractor locally. Each source stores id, URL or filename, provider,
retrieval time, sha256 of the content, sections, page offsets (PDF), warnings, extraction status
and trust (`untrusted`). Extraction status is measured: PDF is `complete` only when every page
yielded text and nothing was undecoded or skipped (details in [tools.md](tools.md)). Page
numbers come only from the extractor's page offsets; when the page tree is unusable there are
no page numbers.

## Evidence model (`research.evidence.v0`)

`id, claim, excerpt, source_id, location {char_start, char_end, section, page},
subquestion_id, evidence_type, type_basis, publication_date (+basis), retrieved_at, trust,
extraction_status, verification_status, limitations, related, terms, polarity, quantities,
methods, conditions, assumptions, user_decisions`.

* `excerpt` is the exact text at `location` in the stored document; `claim` is the same
  sentence with whitespace normalised. Rules never paraphrase.
* Types: `established_fact`, `published_research_finding`, `observational_evidence`,
  `logical_inference`, `hypothesis`, `unverified_claim`. The basis (cue words, scholarly
  record) is stored. **`established_fact` is never assigned automatically**; only the user
  can set it (`PATCH /research/evidence/{id}`), and the decision is recorded.
* Verification status: `unverified`, `single_source`, `corroborated` (agreement from an
  **independent origin**: a different host or upload hash), `contested`, `user_verified`,
  `rejected`. Repetition from the same origin does not corroborate, and corroboration never
  changes the evidence type.

## Source quality

Criteria per source: identity, publication type, originality, methodology available,
publication date, supporting evidence, limitations stated, extraction, independent
corroboration; each with its basis. A qualitative tier follows a written rule (higher:
identified + scholarly non-preprint + methods; lower: unknown identity or web page without
methods; otherwise moderate). There is no numeric reliability score because there is no
evaluated method for one. The report states that source quality is not claim truth.

## Comparison and contradictions

Evidence on the same topic (term similarity) is compared pairwise: direction (increase,
decrease, null), reported values (> 25 % apart in a shared unit), measurement units, methods,
conditions and stated assumptions. Relations: `agree`, `agree_direction_differ_magnitude`,
`disagree`, `related`. Each disagreement becomes a contradiction with status `unresolved`,
**both sides kept**, and possible explanations derived from the recorded differences. Nothing
is averaged or merged.

## Gaps and hypotheses

Gaps: unanswered sub-questions, single-source findings, conflicting findings, stated
limitations, under-explored relationships (concepts never studied together), incomplete
extraction, unavailable providers, pending approvals, no evidence. Each has a follow-up.

Hypotheses are produced only from a contradiction with recorded differences or from an
under-explored relationship, at most five, each with supporting observations, assumptions,
alternative explanations, missing evidence and verification methods, status `untested` and
the label "HYPOTHESIS: generated by rules … not a finding, not verified and not a discovery".

## Agents

| Role | What it does here |
|---|---|
| Research | discovery and acquisition (tool calls as `agent:research`) |
| Scientific | reviews the evidence (Coordinator assignment); model interpretation in mode `model` |
| Mathematics | added when evidence contains quantities; no computation tool exists yet |
| Data Analysis | added when a CSV source is used |
| Verification | the Coordinator's verifier; the engine's traceability check |
| Coordinator | consolidates the agent results without merging disagreement |

The review runs through the existing Coordinator, so every agent model call still goes
through the Router and Guardian. The evidence digest given to agents carries no URLs or file
names (so no agent turns quoted text into a tool proposal) and is wrapped as a `<document>`,
which taints that agent run. Agents propose only.

## Model interpretation (optional)

`options.mode = "model"`: the evidence (fenced as untrusted) goes to the Router as
`agent:scientific` with the research's privacy level, so confidential research is only sent to
models the privacy policy allows. The answer must be JSON statements that cite existing
evidence ids and do not call anything an established fact or a discovery; otherwise it is
rejected (`invalid_model_output`) and the rules output is kept. Accepted statements are
labelled "model interpretation (unverified)". With no model configured the stage is
`unavailable`.

## Memory

At the start, memories of the same project relevant to the question are listed in `receive`
as context (never cited, never evidence). At the end, a `task_outcome` system record
(objective, counts, completeness, research id) is stored for the project; up to three
corroborated findings (as inferences) and three hypotheses are stored only as **candidates**
the user must confirm. Hypotheses never become factual memories automatically. Memory scope
rules keep projects separate.

## Reports and citations

`research.report.v0` sections: title, research question, objectives, scope, methodology,
sources (with quality), findings, evidence comparison, contradictions, research gaps,
hypotheses, limitations, conclusions, references, completeness, model interpretation, agent
review, notice. Markdown is stored with it.

* Citation labels (`S1`, `S2`, …) are assigned only to sources that were **acquired and
  used**; labels are stable across runs of the same research.
* References contain only retrieved metadata, each with its basis (retrieved title,
  provider-reported authors/date/venue/DOI marked "not verified", document metadata, retrieval
  time, sha256, tool execution id). Nothing is filled in.
* Every finding lists its evidence ids and citations. The traceability stage checks every
  finding → evidence → source → citation link and that each excerpt still matches the stored
  document; a failure fails the run.
* `completeness` lists incomplete stages, pending approvals, unavailable providers and
  partial extractions; the Markdown repeats them.

## Trust and Guardian

* All source content is untrusted; instructions inside sources are data. Sources cannot
  change policies or tool permissions: the engine only calls `submit` (proposal) and the user
  decides through Guardian.
* Uploads and quoted material in the question taint the research scope
  (`request:{research_id}`), so further tool actions in it need approval
  (`tainted_action`).
* Only `user:` actors can start, continue, upload or record evidence verdicts.
* Starting or changing research is off in the preview profile (`research_enabled: false`);
  resolving approvals additionally needs `admin_actions_enabled`.

## Persistence (migration 0010)

`research_project`, `research_run`, `research_stage`, `research_source`,
`research_document`, `research_evidence`, `research_claim`, `research_contradiction`,
`research_hypothesis`, `research_citation`, `research_report`, plus `content_taint`. Writes
are transactional; runs left `running` by a stopped process become `interrupted` at
start-up and can be continued.

## API (`/api/v1/research`, token required)

| Method | Path | Purpose |
|---|---|---|
| GET | `/research` | list (optionally by project), `enabled` |
| POST | `/research` | start: `question`, `project_id`, `privacy`, `options {max_sources, mode, agents}` |
| GET | `/research/{id}` | research, runs, sources, citations, pending approvals |
| POST | `/research/{id}/continue` | new run with the same specification |
| POST | `/research/{id}/documents` | upload (`filename`, `content_base64`, ≤ 10 MiB) |
| POST | `/research/{id}/approvals` | approve/deny pending executions (Guardian resolve as the user, then the tool pipeline) |
| GET | `/research/runs/{run_id}` | stages, evidence, claims, contradictions, hypotheses, report |
| GET | `/research/runs/{run_id}/report?format=json\|markdown` | the report |
| GET | `/research/sources/{source_id}` | source with extracted document (text ≤ 20 000 chars) |
| PATCH | `/research/evidence/{id}` | user verdict: `user_verified`, `rejected`, `established_fact` |

## Live validation (manual only)

`scripts/live_research_validation.py` runs one research through the real stack
(`build_context`: WebClient with the owner's proxy, OpenAlex/arXiv adapters, Guardian, tool
service, extractor, Research Engine, persistence). It refuses to run under `CI`, needs
`--live`, uses a fixed public question with privacy `public` and no project, writes to a
separate data directory (`.live-validation/`, git-ignored), and approves the research's own
pending searches and retrievals only with `--approve-retrievals` (through Guardian as the
user). Model mode is requested so the report shows the interpretation stage as unavailable
when no model is configured.

With `--only-hosts api.openalex.org,export.arxiv.org,arxiv.org` the WebClient enforces that
exact list itself (`web_only_hosts`, see [tools.md](tools.md#proxy-day-125)); candidates on
other hosts (for example `doi.org` links from OpenAlex) are reported as skipped. The script
also audits egress: it records every TCP connection and every proxy `CONNECT` target of the
process and reports any destination outside the list as a violation (non-zero exit). It
writes `report-<run>.md` and the complete run as `run-<run>.json` to the data directory.

Environment note (Day 12.5 sandbox): the sandbox proxy's own allowlist is broader than these
three hosts. Probed with raw `CONNECT` requests, it also admits package registries (`pypi.org`,
`registry.npmjs.org`) and GitHub (`github.com`, `api.github.com`); it refuses unrelated hosts,
loopback, private ranges and cloud-metadata addresses. The three-host restriction for the live
run is therefore enforced by V.E.C.T.O.R. (and checked by the egress audit), not by the proxy.

## Limitations

* The engine itself is offline-tested only. In the Day 12 acceptance check the OpenAlex and
  arXiv adapters and the PDF extractor ran on live public responses (through a proxy
  transport, see [verification/day12-acceptance.md](verification/day12-acceptance.md));
  SearXNG, websites and models were not contacted. Behaviour on real-world pages
  (boilerplate, paywalls) is unmeasured, and real PDFs extract as partial and noisy.
* Understanding, extraction and comparison are lexical rules: they miss paraphrases, negation
  in complex sentences and cross-sentence claims; topic similarity is term overlap. Evidence
  types are cue-based and can be wrong; the basis is recorded so the user can check.
* Providers are not filtered by date or geography; the time window is recorded only.
* No OCR, no table extraction, no citation-graph traversal, no deduplication of the same work
  found under different URLs, no full-text access behind paywalls.
* Mathematics and Data Analysis have no computation tools yet; their role is limited to the
  Coordinator review.
* The HUD does not show research (the HUD is frozen); the API is the interface.
* Nothing has been measured on the reference Chromebook.
