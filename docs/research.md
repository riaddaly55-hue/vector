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

## Deep research (Directive #4, capability 16)

Ask in the chat ("Research: what is the critical temperature of magnesium diboride?", "what do
papers report on ...", "ابحث في الأوراق العلمية عن ...") or in the Research workspace. The run
works in the background; what needs approval waits in the workspace, and once the last approval is
decided the run goes on by itself. "What did the research find?" gives the answer in the chat.

* **Search** (`research/sources.py`, `tools/scholarly.py`): OpenAlex (open access only) and arXiv
  are asked for the subject and the property, not the whole sentence. A preprint and its journal
  version are one work and read once. When an address cannot be read, up to two other open copies
  are tried; each is a tool call that Guardian decides. An Arabic question is put into English by
  a model through the Router (only the asker's own words are sent, on the asker's behalf); if no
  model is allowed, the report says so.
* **Whose words**: a question made from retrieved text or private material does not search by
  itself: each search waits for the owner. Research from the chat keeps the privacy and the project
  of the request. A no to a paper is also a no to its copies. A site may redirect to another public
  address without a new question; every address is checked, and private ones are refused.
* **Reading** (`vector.papers`): PDFium in a process of its own with 40 s, 2 GB and 48 MB per
  document. Before it looks at the document it gives up the network (empty network namespace), all
  files (Landlock), root, and further processes. Where the system does not offer one of these (old
  Linux, macOS, containers without namespaces) that one is missing and the others hold. Without the
  `documents` extra or on a failure the older reader in Python is used, in the same closed process.
* **Values** (`research/units.py`, `research/figures.py`): when the question asks for a known
  property of something (about 40 properties: strengths, moduli, conductivities, temperatures,
  efficiencies, ...), numbers with a fitting unit are taken from the sentences that name the
  property. Whose value a sentence states is read from its grammar ("copper on a pad with a
  conductivity of 6", "higher than aluminium (237)", "copper oxide"). Only a plain name owns
  a value: a word before or behind it that is not known to be harmless ("copper heat pipe", "sintered
  copper wick") leaves the owner open. Left out: numbers of another
  material or property, settings of the test, wishes and denials, changes and errors ("by 20 %"),
  lists of several samples, tables and graphs. Short names a paper introduces are learned
  ("magnesium diboride (MgB2)").
* **What counts**: statements about the subject itself before those of a text about it, the plain
  material before a doped or composite one, measured before calculated. The rest is shown as "not
  in the range". Each source gives one middle value; its own results count before quoted ones.
* **Confidence** says how well the sources read agree, not how likely it is that they are right.
  High: three or more independent works within 10 % of the middle one, two of them with a
  result the authors call their own ("we measured", "this work", "was found") and two that name the
  subject clearly as the owner of the value. Medium: two or more within 25 %, at
  least one naming the subject clearly, and all values near each other; the text says when they
  mostly quote others. Low: everything else, and always for one source. A
  value a factor of about 1000 off is marked as a possible slip of units.
* **Citations**: each value and statement is stored evidence with its exact place; `[S1, p. 12]`
  opens the paper at that page, and "Show in source" marks the sentence in the stored text.

Tools: `research.start` (R1, only for the owner, reaches nothing itself), `research.answer` (R0,
its text is untrusted like the papers it quotes).

Limits: sentences are read by rules, so values can be missed or, more rarely, misread: check the
marked sentence before using one. Values from tables and graphs are not read. Subscripts and
powers can be lost in a PDF ("10³" as "103"). Papers behind a paywall are not read. Publishers may
refuse automated readers; then only the archives remain.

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

* `excerpt` is the exact original text at `location` in the stored document; `claim` is the
  same sentence in the normalised text (line breaks, hyphenation, letter-spacing, spacing;
  see "Text normalisation"). Rules never paraphrase, complete or repair a quotation.
* Day 12.6 fields: `excerpt_quality` (`complete` or `limited`), `quality_notes` (why:
  starts mid-sentence, no sentence end, fewer than six words, caption, author list, cut at
  the length limit), `normalization` (what differs between `claim` and `excerpt`), `context`
  (neighbouring sentences, normalised, not part of the quotation) and `source_relevance`.
* Selection: a sentence needs a distinctive concept term and at least two concept terms
  (field-generic words such as "battery" or "capacity" never qualify a sentence alone);
  complete sentences are preferred, and a fragment is used only when a source has no
  complete sentence for that sub-question, marked `limited` with a limitation. Headings and
  reference lists are never evidence. Pages come from the extractor's page offsets.
* Types: `established_fact`, `published_research_finding`, `observational_evidence`,
  `logical_inference`, `hypothesis`, `unverified_claim`. The basis (cue words, scholarly
  record) is stored. **`established_fact` is never assigned automatically**; only the user
  can set it (`PATCH /research/evidence/{id}`), and the decision is recorded.
* Verification status: `unverified`, `single_source`, `corroborated` (agreement from an
  **independent origin**: a different host or upload hash), `contested`, `user_verified`,
  `rejected`. Repetition from the same origin does not corroborate, and corroboration never
  changes the evidence type.

## Source relevance (Day 12.6)

`vector.research.relevance` rates whether a source is about the question, separately from its
quality (a reputable source can be irrelevant; a relevant source is not a validated finding).

* Concepts come from the specification: for an effect question the first is the **subject**
  (the material or factor, e.g. "graphene anodes"), the second the **outcome** ("lithium-ion
  battery capacity"). Terms are split into *distinctive* and *generic*; generic terms are
  words shared by a field ("battery", "capacity", "anode", "performance", "effect") and
  count with weight 0.35.
* Components, each with its value, weight and basis (matched terms): `subject` 0.35,
  `outcome` 0.20, `title` 0.15, `subquestions` 0.10, `full_text` 0.20 (only after
  retrieval; otherwise the weights of the available components are renormalised).
* Classes: `directly_relevant` (all distinctive subject and outcome terms in the title or
  abstract, outcome coverage >= 0.5, score >= 0.55), `related_background` (a distinctive
  subject term, score >= 0.35 and some outcome coverage or the whole subject phrase),
  `weakly_related` (a subject term with little else, or only the field's vocabulary),
  `irrelevant`.
* Selection: candidates are scored from title and abstract (provider abstract or search
  snippet) and retrieved in class order, directly relevant first, then background. Weakly
  related and irrelevant candidates are never retrieved and never fill the source limit;
  they are listed in the acquire stage (`excluded`) and the report ("Candidates not used").
  After retrieval each source is scored again with its normalised text; a source whose text
  does not support the subject leaves the evidence collection (`excluded_after_full_text`).
  Background sources keep a limitation on their evidence.
* Uploads and project sources are scored too and follow the same full-text rule.

## Text normalisation (Day 12.6)

`vector.research.normalize` builds an analysis copy of each document's extracted text with an
exact character map back to the original (the original is kept unchanged, and every
quotation is taken from it). Repairs, each counted: line breaks inside paragraphs, blank lines
inside a sentence (common in PDF extraction), end-of-line hyphenation (compounds such as
`lithium-ion` keep the hyphen), formula subscripts on separate lines (`Mn`/`3`/`O`/`4` →
`Mn3O4`), letter-spaced words joined only when the joined word occurs unsplit elsewhere in
the same document (`phospha te` → `phosphate`; common words such as `in to` are never joined),
collapsed spaces. Headings (numbered, well-known section names, short upper-case lines) and
the start of a reference list are recorded. Sentence boundaries respect abbreviations
(`et al.`, `Fig.`, `e.g.`), initials and decimals. The normalised text and the repair counts
are stored with the document (`body.normalized`).

### Fixes from the live arXiv run (2026-12-15)

The live OpenAlex/arXiv run showed four defects on real papers (arXiv 2406.16747 and
2110.11299). Each fix is now in place:

* **Word spacing (PDF parser).** `vector.tools.pdf` treated a TJ offset as a word gap only
  below -250. pdfTeX's Times writes the interword gap as offsets from about -200 to -370,
  often exactly -250, while kerning stays within -60 to +30. The threshold is now -150
  (`WORD_GAP`).
  * Joined lower-case runs of 18 or more letters fell from 235 to 0 in one paper and from 258
    to 1 in the other.
  * No false splits were found when checking adjacent fragments against the document's own
    vocabulary.
  * One residual join remains ("offully") where the gap is tighter.
* **Ligatures (PDF parser).** Simple fonts without a ToUnicode map, or whose map lacks a
  code, are decoded from the glyph names in their `/Encoding /Differences` (`fi`, `fl`, `ffi`,
  `uniXXXX`, …).
  * Before: "Efcient", "gure". Broken ligature words: 0 after the fix.
* **Headings and boundaries (normaliser).**
  * Small-capital headings extracted letter-split (`R EFERENCES`, `1 I NTRODUCTION`) are
    recognised, so the reference list is found.
  * Lines repeated three or more times (running headers) are left out of the analysis text.
  * Figure or table captions start a new paragraph.
  * Formula lines and wrapped `results.` lines are no longer headings.
* **Evidence filters.** Bibliography-style entries (`Surname, I., Surname, I., …` or `[12] …`)
  and runs of table cells are never evidence, even where no reference heading was recognised.

Result on the same two papers and question:
* before: 9 evidence items, one of them a reference entry, one crossing a running header and
  caption, three with joined words and two with lost ligatures;
* after: 12 complete sentences with readable text and correct section names, and no
  reference or table items.

Remaining: small capitals inside body text (`S PARSE K`) and the order of multi-column
layouts are not repaired.

## Source metadata (Day 12.6)

* Scholarly provider metadata takes precedence. arXiv records keep the title, authors,
  abstract, publication and update dates, arXiv identifier and version, DOI and journal
  reference when the feed has them, primary category and URL. OpenAlex records keep the
  abstract and a publication type derived from the work type and the primary source type.
* Canonical publication types: `preprint`, `journal_article`, `conference_paper`, `other`,
  `unknown`, each with `publication_type_basis`. arXiv records are preprints; a journal
  reference reported by the authors is recorded but not treated as verified publication.
  An OpenAlex `article` without a journal source is `unknown`.
* The document's internal metadata (PDF Info title, author, dates) is stored separately
  (`document_metadata`) and shown separately in references. A document title is used only
  when no provider title exists and it does not look like a file name ("Microsoft Word -
  …", file extensions, placeholders such as "Untitled", single tokens with underscores);
  rejected titles are recorded (`document_title_rejected`). Every title has a `title_basis`.
* Scholarly sources are stored with kind `scholarly` (they were stored as `web` before).

## Research status layers

Reports carry `completeness.research_status`, also printed as "Research status" in Markdown:
sources retrieved, directly relevant, related background, excluded after reading,
candidates not retrieved, evidence extracted (complete and limited), scientific
interpretation (stage status; no model is configured, so it is unavailable or skipped) and
verified conclusions (user-verified only). Retrieval, relevance, extraction, interpretation
and verification are separate: none implies the next, and resolving citations does not make
a report scientifically reliable.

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
review, calculations (Day 13), notice. Markdown is stored with it.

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

## Calculations (Day 13)

`POST /research/{id}/computations` (`tool_id` = a `math.*`/`science.*` tool, `arguments`,
`purpose`, optional `inputs_from` evidence ids) runs the tool **through the tool service**,
so Guardian decides it like any other call, and links the stored computation record to the
research with its purpose and input provenance (evidence ids of this research, or
"user-provided"). Unknown evidence ids, other tools and non-user actors are refused.

The report keeps calculations in their own `calculations` list and `## Calculations` Markdown
section, apart from evidence, findings, model interpretation and hypotheses, with the
computation id, operation, status, verification status, result, units, assumptions and
warnings. The section opens with: "A computation cannot independently establish the truth of
its input assumptions". A calculation is never counted as evidence, never supports a finding
and never changes a conclusion. Calculations linked after a run appear in `GET
/research/{id}` immediately and in the next run's report.

## Simulations (Day 14)

`POST /research/{id}/computations` with `tool_id` `science.simulate_ode` (or `POST
/simulations` with `research_id`) links a simulation ([simulation.md](simulation.md)) to the
research. Reports keep simulations in their own `simulations` list and `## Simulations`
Markdown section (before Hypotheses), apart from evidence, literature claims, findings,
calculations and hypotheses: simulation id, name, equations, parameters, initial state, span,
solver and tolerances, final values, verification status, estimated error and warnings. The
section states that a simulation computes the consequences of its assumptions and cannot
establish that they represent reality; a simulation is never evidence and never supports a
finding. `GET /research/{id}` lists them under `simulations`; calculations exclude them.

## Engineering analyses (Day 15)

`engineering.analyze` with a `research_id` (tool call, or `POST /engineering/analyses`) links
an engineering analysis ([engineering.md](engineering.md)) to the research. An unknown research
id is refused. `GET /research/{id}` lists them under `engineering_analyses`: id, name, domain,
status, verification status, execution id and the status
`engineering_feasibility_not_established`. The analysis's calculations and simulations are
linked as computations, under `calculations` and `simulations`, with their own verification
status. An engineering analysis is never evidence and never supports a finding.

Since Day 15.1, reports carry an `engineering` list and a `## Engineering analyses` Markdown
section (between Simulations and Hypotheses). Each analysis lists its requirements,
assumptions, candidate designs, calculations, simulations (with computation and execution ids),
verification results, uncertainties and unsupported conclusions. The analysis's computations
stay in the Calculations and Simulations sections, marked "part of engineering analysis …", and
the limitations state that engineering analyses are not evidence.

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

### Durable runs (2026-12-15, ADR-0031)
- In the gateway every run is a `research.run` job (`run.summary.job_id`) with dedup key
  `research:{id}`: one run per research across processes (a second start gets 409), its lease is
  renewed while it works, and its outcome is recorded on the job.
- `background: true` on `POST /research` or `/continue` returns the new `running` run at once;
  poll `GET /research/runs/{run_id}`. A long run is no longer tied to one HTTP request.
- Shutdown stops background runs and records them `interrupted` (job `failed`, code
  `cancelled`). A crash leaves the job to the next start-up, which marks it `interrupted`, and
  the run is marked `interrupted` too. Nothing restarts on its own: the owner continues the
  research, because a run may wait on network approvals the owner gives.
- A continuation reuses the specification of the first run that recorded one; a run cut off
  before it understood the question has none, so the next run understands it afresh.
- Tests: `test_research_runs_are_durable_jobs_one_per_research`,
  `test_background_run_returns_at_once_and_records_its_outcome`,
  `test_stopping_the_gateway_interrupts_background_runs_honestly`.

## API (`/api/v1/research`, token required)

| Method | Path | Purpose |
|---|---|---|
| GET | `/research` | list (optionally by project), `enabled` |
| POST | `/research` | start: `question`, `project_id`, `privacy`, `options {max_sources, mode, agents}` |
| GET | `/research/{id}` | research, runs, sources, citations, pending approvals |
| POST | `/research/{id}/continue` | new run with the same specification (`background: true` returns at once) |
| POST | `/research/{id}/documents` | upload (`filename`, `content_base64`, ≤ 10 MiB) |
| POST | `/research/{id}/approvals` | approve/deny pending executions (Guardian resolve as the user, then the tool pipeline) |
| GET | `/research/runs/{run_id}` | stages, evidence, claims, contradictions, hypotheses, report |
| GET | `/research/runs/{run_id}/report?format=json\|markdown` | the report |
| GET | `/research/sources/{source_id}?around=<char>` | source with a 20 000-char window of its extracted text (`text_offset` says where it starts; `around` moves the window to an evidence location) |
| PATCH | `/research/evidence/{id}` | user verdict: `user_verified`, `rejected`, `established_fact` |
| POST | `/research/{id}/computations` | run a `math.*`/`science.*` tool for the research and link it as a calculation (Day 13) or, for `science.simulate_ode`, a simulation (Day 14) |

## Research workspace (temporary functional UI, 2026-12-15)

`open research lab` (or `مختبر البحث`) in the command bar opens `frontend/src/research/ResearchWorkspace.tsx`
(`open research` still opens the design-sheet research screen). It runs nothing by itself.

* **Runs**: start and continue in the background (durable jobs); a running run is polled.
* **Approvals**: each pending network action shows its tool, its arguments, the host it would reach
  (`net.fetch → api.openalex.org`), its risk and Guardian's reason, and when the approval expires.
  The owner approves or denies each one, or all.
  * Deny records the execution as `refused` and never runs it.
  * Approving an expired request records it as `expired` (never run, attempt audited) and says so.
  * A decided execution is not offered again.
* **Report** tab: the latest report.
* **Sources** tab (`ResearchPanels.tsx`): every source with kind, provider, status and the reason
  for `skipped`, `refused` or `failed`. Scholarly records whose full text is on a host outside the
  web allowlist are kept as `skipped (host_not_allowed)` sources with their provider metadata, and
  retrieved later if the host becomes allowed.
  * A source opens to its provider metadata, retrieval time, SHA-256 and quality tier, a warning
    when the text contains instruction-like content, and its retrieved text (untrusted, plain
    text).
* **Evidence** tab: each excerpt with type, verification, source, location, quantities, methods and
  why it was classified so.
  * "Show in source" opens the source text around the excerpt and marks it at its stored location.
  * "Mark verified" / "Reject" are the user's audited decisions.
* **Upload**: txt, md, csv, docx or pdf up to 10 MB, stored as an untrusted upload source; continue
  the research to use it.
* **Graph** tab (`ResearchGraph.tsx`, see [Knowledge graph](#knowledge-graph-v0-adr-0032)):
  * The research's sources, works, concepts, evidence, claims, contradictions and hypotheses.
  * Other researches of the same project that share a work or a concept.
  * Kinds are shown by shape, with a legend that can hide each kind.
  * Picking a node lists its links with their rules. Source and evidence nodes open the source
    view; another research's node opens that research.

Evidence:
* `frontend/src/test/research.test.tsx` (mocked API).
* `scripts/e2e/research_e2e.cjs` (real gateway, no network providers).
* The live run against the real OpenAlex API and arXiv with an egress witness: 48/48 checks covering
  approve, deny, duplicate, reload, stale, interrupted request and gateway restart. See
  [verification/research-live-approval.md](verification/research-live-approval.md).

Not yet: dedicated claims, contradictions and hypotheses views; the final design.

## Knowledge graph v0 (ADR-0032)

`vector.knowledge` projects each research's records into a graph (migration 0021):
`knowledge_node`, `knowledge_edge`. The graph is derived. It holds nothing the records do not,
and `POST /api/v1/knowledge/rebuild` regenerates it.

* **Per-record nodes** (research, source, evidence, claim, contradiction, hypothesis) carry their
  research as `origin` and the stored row as `record_ref`. They are replaced on every sync.
* **Shared nodes** link researches:
  * a `work` is keyed by DOI, then arXiv id (version dropped), then normalised URL;
  * a `concept` is keyed by its case-folded specification term.

  A shared node is removed once nothing refers to it.
* **Edges** each name their research and their rule (`basis`): `about`, `has_source`, `copy_of`,
  `from_source`, `mentions` (the excerpt contains the concept term), `states`, `supported_by`,
  `between`, `based_on`. No edge comes from a model.
* **Sync**: after a run finishes, after an upload and after a user evidence decision. A sync
  failure is logged and never fails the research operation.
* **Isolation**: cross-research links come only from researches in the same project.

| Method | Path (`/api/v1/knowledge`, token required) | Purpose |
|---|---|---|
| GET | `/research/{id}?connected=true` | own nodes, shared nodes and same-project linked researches (`linked_research`, `truncated` at 600 nodes) |
| GET | `/nodes/{id}` | a node with its edges and neighbours |
| GET | `/search?q=&kind=&limit=` | label search, optionally by kind |
| GET | `/stats` | node and edge counts by kind |
| POST | `/rebuild` | re-project every research (audited `knowledge.rebuild`) |

Tests: `backend/tests/test_knowledge.py`. They cover:
* provenance of every node and edge;
* idempotence;
* re-projection after a user decision;
* project isolation;
* removal of orphan shared nodes;
* work identity;
* the API;
* a sync failure never failing the research.

Browser check: `scripts/e2e/research_graph_e2e.cjs` ran against a real gateway, on a copy of
the live OpenAlex run's data directory (5 stored researches). It passed 11/11 checks:
* the graph was rebuilt through the API;
* the tab drew every node the API returned (32/32);
* research, source, work, concept and evidence nodes were all present;
* every edge named its research and rule;
* a work listed its `copy_of` links (same work by DOI);
* an evidence node opened its source text with the excerpt marked;
* there were no page errors.

Limits:
* concepts come only from the specification;
* `mentions` is a substring test;
* Core chat does not read the graph yet (`core.context.graph`);
* memory, missions and engineering analyses are not projected yet.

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
* Relevance is lexical: it depends on the words in titles, abstracts and text, and on a fixed
  list of field-generic words (currently tuned with materials and battery vocabulary). A
  paper that discusses the subject in other words can be rated weakly related; synonyms and
  abbreviations (e.g. "RGO" for reduced graphene oxide) are not expanded.
* Normalisation cannot separate superscript citation numbers from subscripts (`NiO1have`),
  does not reconstruct multi-column reading order, and joins letter-spaced words only when
  the document itself contains the unsplit word.
* Providers are not filtered by date or geography; the time window is recorded only.
* No OCR, no table extraction, no citation-graph traversal, no deduplication of the same work
  found under different URLs, no full-text access behind paywalls.
* Mathematics and Data Analysis have no computation tools yet; their role is limited to the
  Coordinator review.
* The HUD does not show research (the HUD is frozen); the API is the interface.
* Nothing has been measured on the reference Chromebook.
