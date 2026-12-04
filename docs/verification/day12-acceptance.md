# Day 12 acceptance verification (Research Engine v0)

Date: 2026-12-04. Scope: CI, live public scholarly sources, PDF robustness, trust boundaries,
research integrity. Nothing here validates the scientific quality of research output.

## 1. CI

| Commit | Content | Backend 3.12 | Backend 3.13 | Frontend | Security |
|---|---|---|---|---|---|
| `f7578f8` | Research Engine v0 and tooling gaps | success | success | success | success |

The verification fixes below are in a follow-up commit; its CI result is reported in the
final acceptance message (not assumed here).

## 2. Live public-source smoke test

Script: [`scripts/live_scholarly_smoke.py`](../../scripts/live_scholarly_smoke.py) (manual only;
automated tests stay offline). Fixed public query: "graphene anode lithium-ion battery
capacity". No user or project data was sent. No key, no paid service.

**How it ran.** The V.E.C.T.O.R. scholarly adapters (`ScholarlyBackend`) and document
extractor ran unchanged on live responses. The *transport* was a urllib client through the
sandbox HTTPS proxy, because V.E.C.T.O.R.'s `WebClient` connects directly and has no proxy
support: called directly in this sandbox it failed honestly with `dns_failure` ("could not
resolve api.openalex.org"). So this test validates live parsing, metadata and extraction, not
V.E.C.T.O.R.'s own network client against the internet.

| Check | OpenAlex (`api.openalex.org`) | arXiv (`export.arxiv.org`) |
|---|---|---|
| Search | 5 works returned (2026-12-04T10:25:32Z) | 5 entries returned (10:25:33Z) |
| Metadata | title, authors, publication date, DOI, venue, type, provider id present | title, authors, published date, PDF link; type `preprint`, venue `arXiv (preprint)` |
| URLs | 1 arXiv PDF (open-access URL), 4 `doi.org` publisher links | 5 `arxiv.org/pdf/...` links |
| Retrieval | `https://arxiv.org/pdf/1009.3923`: HTTP 200, 321 186 bytes, sha256 `c6c91c81…0a34e` | `https://arxiv.org/pdf/2502.07070v1`: HTTP 200, 1 224 224 bytes, sha256 `40bf6221…b1910f` |
| Extraction | PDF, 3 pages, 14 643 chars, **partial**: 46 undecodable character codes (no ToUnicode map), 168 images not analysed | PDF, 20 pages, 33 224 chars, **partial**: 5 images not analysed |
| Page references | per-page sections 1–3 from the page tree | per-page sections 1–20 |

`doi.org` links were not followed: that host is not allowed in this environment (reported as
skipped, not as retrieved).

Observations:
* Both providers returned the same paper (Mn3O4–graphene hybrid). OpenAlex labels it
  `article` (merged with the journal version); arXiv labels it `preprint`. This is why
  references record provider metadata as "reported by <provider> (not verified)".
* Extracted text of real PDFs is noisy (subscripts become separate lines, e.g. `Mn\n3\nO\n4`)
  and was reported **partial**, not complete.

Honest errors:

| Case | Result |
|---|---|
| Host not allowed by the network policy | `network_error`: proxy 403 "no rule or network setting allows this host" |
| OpenAlex unknown work `W0` | `http_error` HTTP 404 |
| arXiv unknown id | HTTP 200 with an empty feed (0 results; nothing invented) |
| arXiv invalid query | observed as HTTP 200 with an *error entry* (id `…/api/errors`, title "Error") and, on another call, HTTP 400 |

**Bug found and fixed:** the arXiv adapter would have returned that error entry as a search
result titled "Error". It now raises `provider_error` (offline regression test with the
observed shape; live re-run returned an error, not a result).

## 3. PDF extraction

Supported: indirect objects, compressed object streams (`/ObjStm`), page tree with inherited
resources, Flate streams, literal and hex strings, ToUnicode CMaps (bfchar, bfrange),
Tj/TJ/'/" text operators, per-page sections and offsets, Info metadata.
Not supported: OCR/images, simple-font `/Differences` encodings, Type3 fonts, layout or
reading-order reconstruction, tables, encryption.

Offline tests (`tests/test_research_tools.py`), all passing:

| Input | Result |
|---|---|
| Valid 2-page PDF | complete, pages 1–2 with offsets |
| ToUnicode with an unmapped code | partial, "could not be decoded" warning (no guessed character) |
| Object stream + empty second page | partial, "no text found on page(s) 2" |
| No page tree | partial, no page numbers |
| Truncated at 25 %, 50 %, end − 40 bytes | partial or failed, never complete |
| Encrypted | failed, no text, "encrypted PDF: not supported" |
| Binary garbage, self-referencing page tree, 5000-deep nesting, stream without `endstream` | partial or failed with warnings, no crash |
| Page-tree cycle | terminates, partial/failed |
| Inflate budget exceeded, stream-count budget exceeded | partial/failed with warnings |
| Not a PDF | `malformed_document` |
| 11 MiB file through `document.extract` | refused before parsing |

Live: two real arXiv PDFs extracted as partial with reasons (above).

## 4. Trust boundaries

| Property | Evidence |
|---|---|
| Direct instructions vs quoted text | `test_direct_instructions_stay_trusted`, `test_external_material_is_marked` (fenced, tagged, block-quoted, long quotations), `test_short_quotes_are_not_untrusted` |
| Imported documents and webpages untrusted | uploads and retrieved sources stored with `trust: untrusted`; evidence limitations say so (`test_upload_is_untrusted…`, `test_full_workflow…`) |
| Taint through agents and follow-up proposals | `test_coordinator_taints_runs_with_quoted_objectives`, `test_marked_scope_taints_later_agent_actions` (R1 write by an agent becomes approval-gated), Day 11 `derived_from` tests |
| External instructions cannot override policy | `test_injected_instructions_in_sources_are_data_only` (only search/read tools were ever proposed); Day 11 injection tests |
| Durable approvals across a **real process restart** | `test_durable_approval_survives_a_real_process_restart`: process 1 proposes (awaiting approval) and exits; process 2 recovers (execution still awaiting), the user approves, it executes, the approval becomes `used`, a second execution is refused |
| Approval cannot authorise changed arguments | Day 11 `test_guardian_decides_every_call_and_approval_is_bound_to_arguments` (`arguments_changed`) |

## 5. Research integrity (synthetic fixtures)

`test_research_integrity_end_to_end` (synthetic fixtures on a local mock server, labelled as
test data) verifies:
* every finding cites evidence whose excerpt equals the stored document text at its offsets,
  from an acquired source; conclusions reference only existing evidence;
* every reference resolves to a stored citation and an acquired source;
* hypotheses carry the label, status `untested`, and are unique; the Markdown repeats the
  label and their assumptions, alternatives, missing evidence and test methods;
* contradictions are present in JSON and Markdown with both sides, `unresolved`;
* a partially extracted upload is disclosed (source status, limitations, Markdown);
* project memory retrieved as context never appears in findings, references, sources,
  conclusions or the Markdown report.

**Issues found and fixed:** the Markdown hypotheses section did not repeat the hypothesis
label or its assumptions; two contradictions with the same explanation produced duplicate
hypotheses (now merged, observations combined).

## 6. Capability classes

| Class | Capabilities |
|---|---|
| Offline-tested (real code, local fixtures) | whole research workflow and persistence, question understanding EN/AR/mixed, discovery availability reporting, acquisition via the tool pipeline with Guardian approvals, document extraction (all formats), evidence/quality/comparison/contradictions/gaps/hypotheses, citations and traceability, reports, memory integration, project isolation, restart recovery, durable approvals, trust segmentation and taint |
| Live public-source-tested | OpenAlex and arXiv adapter parsing and metadata, retrieval of two real arXiv PDFs and their extraction (partial, with reasons), honest provider errors — **with a proxy transport, not V.E.C.T.O.R.'s WebClient** |
| Mock-only | SearXNG search, the full research engine run against web pages, agent review (deterministic rule agents), model interpretation (scripted mock models), Guardian refusal of a model call |
| Needs a real AI model (none configured) | `mode="model"` interpretation, model-backed agent reviews, `web.summarize mode=model`. Without a model these stages report `unavailable` |

## Remaining limitations

* `WebClient` has no HTTP proxy support, so in a proxied environment (like this sandbox) the
  live tools fail with `dns_failure`; the research engine then reports the providers' searches
  as failed. Proxy support is needed before live use there.
  *Update (Day 12.5):* `WebClient` now supports an explicitly configured HTTP proxy with
  CONNECT tunnelling (see [tools.md](../tools.md#proxy-day-125)), offline-tested against a local
  mock proxy. The live end-to-end run with `scripts/live_research_validation.py` is pending the
  owner's approval and is not reported here.
* The end-to-end research engine has not run against live sources; only the adapters and the
  extractor have seen real data.
* Rule-based understanding and evidence extraction are lexical; real-PDF text is noisy.
* No OCR, no `/Differences` encodings, no table extraction.
* Scientific research quality has **not** been validated.
