# Live verification: research approvals with the real OpenAlex provider (2026-12-15)

What was tested, on what, and what was found. Run in the development container against the real
OpenAlex API and real arXiv PDFs through the real gateway and a real browser (Playwright Chromium).
No mocked search provider was used, and Guardian was not changed for the test.

## Setup

| Item | Value |
|---|---|
| Gateway | `scripts/e2e/chat_stack.py --mode mock --scholarly openalex` (profile `test`, approval TTL 60 s). `--mode mock` only stubs the **chat** model; research runs in its rules mode and the scholarly provider is the real OpenAlex API |
| Network | `VECTOR_WEB_ONLY_HOSTS=["api.openalex.org","arxiv.org"]` (strict allowlist); `VECTOR_WEB_PROXY_URL` points at the egress witness |
| Egress witness | `scripts/e2e/egress_log_proxy.py`, a CONNECT proxy that logs every outbound connection the gateway opens (time and host:port) before forwarding it. It is independent of the gateway: its log is the proof of when anything left the machine |
| Browser driver | `scripts/e2e/research_live_approval.cjs <url-file> <egress.jsonl> <out-dir> <phase>`; phases `main`, `interrupt`, `pre`, `post` |
| UI | the production build of the frontend served by the gateway; everything is clicked in the research workspace (`open research lab`) |
| Result | **48 of 48 checks passed** on the final code (main 34, interrupt 4, pre 2, post 4, each phase also asserts no page errors) |

The whole session produced exactly **5 outbound connections**, every one after an approval:

```
api.openalex.org:443   approved search (case A)
arxiv.org:443          approved full text 1 (case A, round 2)
arxiv.org:443          approved full text 2 (case A, round 2)
api.openalex.org:443   approved search (interrupted request case)
api.openalex.org:443   approved search (restart case)
```

The deny and stale cases produced none.

## A. Approve (research: "How do sparse attention transformers handle long sequences efficiently?")

1. The question was typed into the workspace and started (a background job).
2. The approvals panel showed the pending call exactly as the tool service recorded it:
   * tool `web.search_scholarly`;
   * arguments `max_results: 5 · provider: openalex · query: How do sparse attention transformers…`;
   * the external operation, "Would reach: net.fetch → api.openalex.org";
   * the risk and Guardian's reason, "Risk 2 · R2 exceeds autonomy L1";
   * a live countdown, "Approval expires in 57 s".
3. The egress log was still empty 3 s after the request, and again after a full page reload. The
   reload is proven: a window marker set before it did not survive it. After the reload the same
   single approval was shown.
4. A duplicate approval was sent through the API at the same moment as the Approve click.
   * One request won (the API call, HTTP 200). The other was refused and the UI reloaded to the real
     state.
   * Guardian recorded exactly one `approval.resolve approved`, one `approval.consume` and one
     `execute`. There was one execution and one CONNECT, 0.01 s after approval.
5. Continue: the 5 OpenAlex records were processed.
   * 2 full texts (arXiv) were selected for retrieval, and each became its own approval: tool
     `web.read_document`, "net.fetch → arxiv.org".
   * Nothing was fetched before "Approve all". After it, exactly 2 CONNECTs to `arxiv.org:443` were
     made, and no other host was contacted.
6. Continue again (run 3, `completed`):
   * 2 sources were acquired;
   * 2 were kept as `skipped (host_not_allowed)` (Big Bird on proceedings.neurips.cc, Long Range
     Arena on openreview.net), with their provider metadata;
   * 1 record was below the relevance threshold;
   * 9 evidence items were extracted;
   * the report (9,255 chars) cites both retrieved papers by title.
7. In the new Sources and Evidence tabs:
   * every source is listed with its status and reason;
   * a source shows its OpenAlex metadata (authors, date, venue, DOI, type), retrieval time,
     SHA-256, quality tier and the retrieved text;
   * "Show in source" on the evidence item furthest into its PDF (char 52,208) opened a text window
     around that offset and marked the exact stored excerpt;
   * "Mark verified" stored `user_verified`, audited as `research.evidence ok`.
8. Upload: a Markdown file was chosen in the workspace. It was stored as an `upload` source with
   trust `untrusted`, and no egress occurred.

Guardian audit (approval `b115e225…`): `authorize:tool:web.search_scholarly@0.1.0 ask` →
`approval.resolve approved` (user:owner) → `approval.consume … ok` → `execute:web.search_scholarly ok`.
Each full-text retrieval has the same four records for `web.read_document`.

## B. Deny ("How does sodium-ion battery cycle life compare with lithium iron phosphate?")

* Deny was clicked on the pending search.
* The item left the list, and no CONNECT was made (checked 3 s later).
* The execution is recorded as `refused`, error `approval_denied`, never started.
* Audit: `authorize … ask` → `approval.resolve denied` (user:owner); there is no consume and no
  execute.

## C. Stale approval ("What limits the efficiency of perovskite solar cells?")

* The test waited 66 s, past the 60 s TTL. The workspace then showed "This approval request has
  expired…", and Approve was clicked anyway.
* The UI said "The approval request had expired, so nothing was fetched." The item left the list.
* The execution is recorded as `expired`, never started, and no CONNECT was made.
* Audit: `authorize … ask` → `approval.expire expired` (system:guardian) →
  `approval.resolve refused` (user:owner, reason `expired`); there is no consume and no execute.

## D. Gateway killed while an approval is pending

* `pre`: a research was started and left pending, with no egress.
* The gateway was killed with SIGKILL and restarted on the same data within 6 s (inside the
  approval's 60 s deadline).
* `post`: the approval was still listed and still had no egress. Guardian's
  `approvals.reload ok` is in the audit.
* Approving it ran the search once, with one CONNECT after the approval.

## E. Interrupted request

* The browser sent an approval and aborted the request 5 ms later (`AbortError`), as a closed tab or
  a lost connection would.
* The gateway still completed the decision: one resolve, one consume, one execute and one CONNECT.
* After a real reload the UI showed no pending item.
* A resubmission was refused (`404 not_pending`), and the total stayed at one search.

## Defects found by this run and fixed

| Defect | Fix | Regression test |
|---|---|---|
| Deny resolved the Guardian approval but left the tool execution `awaiting_approval`, so it stayed in the list | the approvals endpoint records both outcomes through `ToolService.execute_approved` (denied → `refused`, never run) | `test_denying_a_research_retrieval_through_the_api_refuses_it_without_running` |
| Pending approvals were read from the discover stage's stored snapshot, so a decided execution was offered again | `pending_executions` keeps only executions whose record is still `awaiting_approval` | `test_a_decided_execution_is_no_longer_pending` |
| Approving an expired request returned 403 and left the execution pending forever | the execution is recorded `expired` (never run), the refused attempt is audited, and the UI says so | `test_approving_a_stale_research_retrieval_records_it_expired_without_running` |
| Scholarly records whose full text is on a host outside the allowlist vanished (no source row) | kept as `skipped` sources with provider metadata and the reason, and retrieved later if the host becomes allowed | `test_a_candidate_on_a_disallowed_host_is_kept_as_a_skipped_source` |
| The UI kept a stale run status in the runs list after a run finished | the run read last replaces its row | vitest "starts a run in the background…" |
| A refused decision skipped the reload, so the UI showed a stale item | reload in `finally` | live run |
| Source text was capped at the first 20,000 characters, so evidence deeper in a PDF could not be shown | `GET /research/sources/{id}?around=<offset>` returns a window around the offset, with `text_offset` | `test_a_long_source_text_can_be_read_around_an_evidence_location` |

The first live attempts also showed that the original question (graphene anodes) returns OpenAlex
records whose full texts are all on publisher hosts (nature.com, wiley, osti.gov) that this sandbox
cannot reach. The search itself worked, but nothing could be retrieved. That attempt is why skipped
sources are now kept. The final run uses a question whose results include arXiv full texts.

## Not verified, and gaps observed

* **Extraction quality on real PDFs is weak.**
  * The PDF text loses spaces between words ("TransformerAccelerationwithDynamicSparseAttention").
  * An excerpt can run into a running header or a figure caption.
  * A bibliography entry ("Roy, A., Saffar, M., Vaswani, A., and Grangier, D. Efficient
    content-based sparse…") was extracted as an evidence item.

  These are research-engine quality gaps (`research.flow.extract`), not workspace defects. They are
  recorded, not hidden.

  **Follow-up:** all three were fixed in the next research-engine change. The causes were:
  * the PDF word-gap threshold;
  * ligatures in `/Differences` encodings;
  * small-capital headings hiding the reference list;
  * running headers and captions.

  Measured on the same two arXiv papers; see
  [research.md](../research.md#fixes-from-the-live-arxiv-run-2026-12-15).
* The uploaded document was stored but no later run was started in this session, so its use as
  evidence was not shown live (it is covered by the offline tests).
* The upload form's success note was keyed per research after the final run. That change is only
  checked by the type checker, not by the live run.
* The racing duplicate was the API call against the UI click; two UI tabs were not tested.
* One machine, one browser (Chromium), English only in the live run. The Arabic strings exist and
  are checked for completeness.
* Approval TTL 60 s (test profile); the default profile's TTL is 900 s.

Screenshots (A1–A5, B1–B2, C1–C2, D1–D2, E1) and the JSON results were produced in the session's
scratch directory and sent with the session report; per project rules they are not committed.
