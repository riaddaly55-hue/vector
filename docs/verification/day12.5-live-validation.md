# Day 12.5 live research validation

Date: 2026-12-04. One owner-approved run of the real stack against live public sources.
This validates the integration (network client, proxy, adapters, extraction, engine,
persistence), **not** the scientific quality of the output.

## Configuration

```
uv run python ../scripts/live_research_validation.py --live --approve-retrievals \
    --only-hosts api.openalex.org,export.arxiv.org,arxiv.org \
    --proxy-from-env --proxy-remote-dns --ca-file <sandbox proxy CA bundle>
```

* Question: "What is the effect of graphene anodes on lithium-ion battery capacity?";
  privacy `public`, no project, no user data. Providers OpenAlex and arXiv; no keys, no paid
  service; no model configured (paid spending disabled), so no model call was made.
* Sandbox proxy from the environment, no proxy authentication, proxy resolves names.
* Strict host allowlist in the WebClient: `api.openalex.org`, `export.arxiv.org`, `arxiv.org`.
  The sandbox proxy's own allowlist is broader (it also admits package registries and GitHub);
  the three-host limit was enforced by V.E.C.T.O.R. and checked by the egress audit, which
  aborts the process on any other destination.
* At most 4 sources and 3 approval rounds; 2 rounds were used.
* Results saved in `.live-validation/` (git-ignored, not committed).

## Egress audit

6 TCP connections, all to the local proxy; `CONNECT` targets: `api.openalex.org:443` × 1,
`export.arxiv.org:443` × 1, `arxiv.org:443` × 4. No other destination.

## Runs

| Run | Status | What happened |
|---|---|---|
| 1 | awaiting_approval | two scholarly searches proposed (OpenAlex, arXiv), approved by the user |
| 2 | awaiting_approval | 10 candidates (5 per provider). 4 OpenAlex candidates skipped before being proposed (`host_not_allowed`: `doi.org`, `onlinelibrary.wiley.com`, `www.nature.com`, `corescholar.libraries.wright.edu`); 4 arXiv PDFs proposed and approved |
| 3 | completed_with_gaps | 4 sources acquired and analysed |

## Sources

| Ref | URL | Extraction | Characters | sha256 (prefix) |
|---|---|---|---|---|
| S1 | `https://arxiv.org/pdf/2502.07070v1` | partial: 5 images not analysed | 33 224 | `40bf6221d838833e` |
| S2 | `https://arxiv.org/pdf/1403.2161v1` | partial: 12 images not analysed | 58 157 | `16dffd94aefba8d0` |
| S3 | `https://arxiv.org/pdf/1009.3923v1` | partial: 46 undecodable character codes, 168 images | 14 643 | `c6c91c81e5a2f156` |
| S4 | `https://arxiv.org/pdf/1201.1429v3` | partial: 96 images not analysed | 34 626 | `e95785e85add92f7` |

All PDFs also carry "text order follows the content streams; layout is approximate". S1 and
S3 match the Day 12 smoke test hashes (same files).

## Stages

Completed: receive, understand, scope, subquestions, plan, source_categories, discover,
acquire, extract, classify, compare, contradictions, gaps, traceability, memory.
Partial: agents (scientific agent `no_eligible_model`: no model configured and paid spending
disabled; the verification agent rejected the consolidation accordingly), report.
Unavailable: interpret (no model). Skipped: hypotheses (none justified).
Unavailable providers: project sources (no project), SearXNG (not configured).

Results: 21 evidence items (verbatim excerpts), 19 claims, 0 contradictions, 0 hypotheses,
4 references, traceability 21/21 links checked, no failures.

## Observations (quality issues, not fixed here)

* **Relevance:** S1 (thermal dissipation in battery packs) and S4 (silicon-anode capacity
  fade) are off-topic; arXiv's keyword ranking and lexical sentence matching let them in.
  Only S2 and S3 concern graphene anodes.
* **Excerpt quality:** lexical selection picks fragments ("battery pack under uniform
  operating conditions.") and PDF text has broken words ("al ways", "wa s").
* **Titles:** reference titles come from the retrieved PDF's metadata when present, giving
  "Microsoft Word - Mn3O4graphene arxiv" and "Microsoft Word - Manuscript_Revised" for S3/S4
  (marked "retrieved page or document title"); the provider titles were better.
* **Source kind:** scholarly results are stored with kind `web`.
* The 4-source budget was filled by arXiv PDFs; OpenAlex contributed no retrievable source
  under the strict list (its links point at publisher and DOI hosts).

Scientific research quality has **not** been validated.
