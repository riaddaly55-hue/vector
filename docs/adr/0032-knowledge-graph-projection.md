# ADR-0032: Knowledge graph v0 — a derived projection of research records

**Status:** Accepted (2026-12-15).

## Context
The vision asks for a knowledge graph that connects research, sources, evidence and concepts
across work. The research engine already stores these records with full provenance:
- sources, documents and evidence (with exact text locations);
- claims, contradictions and hypotheses;
- user decisions on evidence.

What was missing:
- **No connections were visible.** Two researches that read the same paper, or ask about the
  same concept, had nothing linking them.
- **The dashboard's "knowledge" panel showed something else.** It drew the capability
  dependency graph, not knowledge.

A second, independent store of "facts" would drift from the records it summarises. It would
also invite treating model output as knowledge.

## Decision
- **The graph is a projection, never a source of truth.**
  - `vector.knowledge` rebuilds the graph from the research records. Every node and edge can be
    regenerated from those records.
  - It sits between `vector.planning` and `vector.memory` in the import-linter layers.
  - The graph holds no fact that the records lack. Deleting the graph tables and calling
    `POST /api/v1/knowledge/rebuild` restores it.
- **Storage** (migration 0021):
  - `knowledge_node`: `kind`, `key`, `label`, `origin`, `project_id`, `record_ref`, `props`.
    It has a unique index on (`kind`, `key`).
  - `knowledge_edge`: `src`, `dst`, `kind`, `origin`, `basis`.
  - Ids are hashes of the identity, so projecting the same records twice gives the same ids.
- **Two kinds of node.**
  - *Per-record nodes* — research, source, evidence, claim, contradiction, hypothesis.
    - `origin` is their research, and `record_ref` names the stored row (`research_evidence:<id>`).
    - They are replaced on every sync of that research.
  - *Shared nodes* — these have no origin. They are removed as soon as no edge refers to them.
    - A `work` is keyed by its DOI, then its arXiv id (version dropped), then its normalised
      URL. arXiv's own DOIs (`10.48550/arXiv.<id>`) map to the arXiv id. Uploads are never
      works.
    - A `concept` is keyed by its case-folded term, taken from the research specification.
- **Every edge states its research (`origin`) and the rule that produced it (`basis`).** The
  rules:

  | Edge | Rule |
  |---|---|
  | `about` | research → concept, from the specification |
  | `has_source` | research → source |
  | `copy_of` | source → work, by DOI, arXiv id or normalised URL |
  | `from_source` | evidence → source |
  | `mentions` | evidence → concept: the excerpt contains the term |
  | `states` | research → claim, contradiction or hypothesis |
  | `supported_by` | claim → evidence |
  | `between` | contradiction → each side's evidence |
  | `based_on` | hypothesis → observations |

  No edge comes from a model. A hypothesis node keeps its label: it is not a finding.
- **Sync points.** The engine re-projects a research:
  - when a run finishes (the latest finished run's evidence and analysis);
  - after an upload;
  - after a user evidence decision.

  `try_sync_research` logs a failure and never raises. The research operation that triggered it
  must not fail because of the derived graph.
- **Project isolation.** `GET /knowledge/research/{id}?connected=true` returns:
  - the research's own nodes;
  - the shared nodes they touch;
  - nodes of other researches that share a work or concept, **only from the same project**.

  The response also lists `linked_research` and `truncated`; at most 600 nodes are returned.
- **API** (`/api/v1/knowledge`, token required):
  - `GET research/{id}`, `GET nodes/{id}` (neighbours), `GET search?q=&kind=`, `GET stats`;
  - `POST rebuild`, which is audited as `knowledge.rebuild`.

  Reads expose only what the research API already exposes to the same owner.
- **Workspace.** The research workspace has a Graph tab.
  - Node kinds differ by shape, because the brand palette is a single warm hue. A legend names
    each kind and can hide it.
  - Picking a node lists its links, each with its rule.
  - Source nodes open the source view. Evidence nodes open the source with the excerpt marked.
    Another research's node opens that research.

## Consequences
- Cross-research connections are visible and explainable: every link names its rule and its
  research.
- **The graph is only as good as the records.** Known extraction gaps carry through to it:
  - bibliography entries extracted as evidence;
  - words joined in PDF text.
- **Concept extraction is limited.** Concepts come only from the specification's terms, and
  `mentions` is a substring test. There is no entity linking and no model.
- **Not in this step:**
  - Core chat does not read from the graph yet (`core.context.graph`).
  - Memory records, missions and engineering analyses are not projected yet.
  - The dashboard panel still shows capabilities.
- The layer can be extended by adding projections for other record types. The rules stay the
  same: derived, rule-named, origin-scoped.
