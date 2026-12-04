# Day 12.6 research quality hardening

Date: 2026-12-04. Offline work only: no live research run was made for this milestone (a
second live run needs separate approval). Nothing here validates the scientific quality of
research output.

## What changed

| Area | Before (Day 12.5) | After (Day 12.6) |
|---|---|---|
| Source relevance | none: candidates retrieved in provider order until the limit | scored by `research.relevance` (subject, outcome, title, sub-questions, full text; documented weights and basis); only directly relevant, then background sources are retrieved; weakly related and irrelevant ones are listed, never retrieved; a source whose text does not support the subject leaves the evidence |
| Titles | PDF Info title replaced the provider title | provider title first; PDF metadata kept separately; file-name-like titles rejected and recorded |
| Metadata | arXiv: title, authors, date, link | plus abstract, arXiv id and version, update date, DOI, journal reference, primary category; canonical publication type with basis |
| Source kind | scholarly stored as `web` | `scholarly` |
| Text | sentences split at every line break of the extracted text | analysis on a normalised copy with an exact offset map to the original (line joins, hyphenation, blank lines inside sentences, formula subscripts, letter-spaced words, headings, reference list) |
| Excerpts | any line matching two terms | sentences with a distinctive concept term; complete sentences preferred; fragments only when nothing better exists, marked `limited`; quotations exact from the original |
| Report | sources and findings | plus per-source relevance, "Candidates not used", and research-status layers (retrieved / relevant / extracted / interpreted / verified) |

## Before and after, on the stored Day 12.5 data (offline re-analysis)

The Day 12.5 live run stored its search results and the four retrieved PDFs' extracted text
in `.live-validation/` (git-ignored). The new rules were applied to that stored data without
any network access. This shows what the new rules *would* select and extract; it is not a
new live run.

**Relevance of the 10 live search results (title and abstract):**

| Provider | Result | Before | After |
|---|---|---|---|
| arXiv | Thermal Dissipation in Lithium-Ion Battery Packs | retrieved (S1) | weakly related (0.353): not retrieved |
| arXiv | Graphene nanoflakes ink anode … lithium-ion battery | retrieved (S2) | directly relevant (0.946) |
| arXiv | Mn3O4-Graphene Hybrid … Anode … Lithium Ion Batteries | retrieved (S3) | directly relevant (0.875) |
| arXiv | Capacity Fade … Silicon Anodes in Lithium-ion Batteries | retrieved (S4) | weakly related (0.468): not retrieved |
| arXiv | Phosphorous Doping of Graphene Anode … | not reached | directly relevant (0.945) |
| OpenAlex | Anode materials for lithium-ion batteries: A review | host not allowed | weakly related (0.454) |
| OpenAlex | Core–Shell Ge@Graphene@TiO2 Nanofibers … Anode | host not allowed | directly relevant (0.875) |
| OpenAlex | All-graphene-battery … | host not allowed | directly relevant (0.790) |
| OpenAlex | Graphene based anode materials for lithium-ion batteries | host not allowed | directly relevant (0.904) |
| OpenAlex | TiNb2O7/graphene composites … anode | host not allowed | directly relevant (0.862) |

With the full text, S1 scores 0.282 and S4 0.291 (both weakly related) and would leave the
evidence collection even if retrieved.

**Titles:** S3 and S4 had "Microsoft Word - Mn3O4graphene arxiv" and "Microsoft Word -
Manuscript_Revised" as titles (from the PDF Info dictionary). Both are now rejected as
file-name-like ("word-processor file name prefix"); the provider title is used and the PDF
title is kept under `document_metadata`.

**Excerpts, before** (Day 12.5 report, verbatim):

* `ion battery based on a graphene nanoflakes ink anode and` [S2]
* `specific  capacity  of  graphene` [S2]
* `battery pack under uniform operating conditions.` [S1, off-topic]
* `in this study) is al ways higher than the to tal delithiation capacity` [S4, off-topic]

21 items, 6 of them from S1 and 7 from S4, both off-topic.

**Excerpts, after** (same stored text, S2 and S3 only; all 11 complete sentences; `claim`
shown, the `excerpt` is the exact original text):

* p1: "Here we report a new class of lithium-ion batteries based on a graphene ink anode and a
  lithium iron phosphate cathode." [S2]
* p2: "Despite all these promising properties, however, such graphene-based material system
  has not been used so far as anode in batteries ." [S2]
* p1: "The Mn3O4 /RGO hybrid could be a promising candidate material for high-capacity,
  low-cost, and environmentally friendly anode for lithium ion batteries." [S3]
* p2: "In conclusion, by selectively growing Mn3O4nanoparticles on graphene oxide to form
  Mn3O4 /RGO hybrid, we enabled Mn3O4approaching its theoretical capacity as an anode
  material for LIBs." [S3]

Repairs counted on S2: 117 letter-spaced words joined (e.g. `phospha te`, `materi al`,
`polycry stalline`), 1 888 blank lines inside sentences joined, 440 formula joins. An audit of
all 242 distinct joins across the four documents found no false join among them.

**Still imperfect** (visible in the same output): some letter-spaced words remain when the
document never contains the unsplit word (`t o`, `o ptimization`, `drop cast in g`); spaces
before punctuation (`anode .`); superscript citation numbers glued to words (`NiO1have`,
`In5addition`); an unrecognised heading run into the next sentence ("Graphene nanoflake anode
The anode electrode …").

## Tests

`tests/test_research_quality.py` (40 tests, offline, synthetic fixtures):

* relevance: relevant vs irrelevant scholarly results; shared generic keywords (thermal
  packs, silicon anodes, generic battery capacity); similar terminology (graphite anodes,
  graphene supercapacitors, sodium-ion graphene anodes); documented components; full-text
  exclusion;
* metadata: file-name-like PDF titles; provider precedence; arXiv identifier, version, DOI,
  journal reference, abstract and preprint identification; OpenAlex publication types;
  provider and PDF metadata kept apart; missing metadata stays missing;
* normalisation: broken words, hyphenation, compounds, formulas, blank lines, paragraph
  boundaries, headings, reference lists, abbreviations, exact offset map;
* excerpts: complete sentences, fragments only when nothing better exists and marked
  limited, exact quotation traceability, page references, partial extraction disclosed,
  generic sentences rejected;
* end-to-end synthetic workflow (local mock OpenAlex and pages): 5 candidates and a limit of
  4, only 3 retrieved, a misleading source removed after reading, provider title kept over
  "Microsoft Word - Manuscript_Revised", journal article vs preprint, exact excerpts,
  research-status counts, Markdown sections.

Existing fixtures were adjusted where the old behaviour was the point being changed: the
research test search fixture now returns each page's text as the search snippet (a real
search engine returns a content snippet; the old fixture returned the word "fixture"), and
the strict-host end-to-end test gives its OpenAlex records on-topic titles so they reach the
host check instead of being excluded as irrelevant.

## Remaining limitations

* Relevance and evidence selection are lexical rules; synonyms and abbreviations are not
  expanded, and the generic-word list is tuned for materials and battery vocabulary.
* Sources are not deduplicated across providers (the same paper from OpenAlex and arXiv).
* No model is configured: there is no model-based scientific interpretation, and the agent
  review stays partial.
* Retrieved, relevant, extracted, interpreted and verified are reported separately; no
  conclusion is verified unless the user verifies it. Citations that resolve do not make a
  report scientifically reliable.
