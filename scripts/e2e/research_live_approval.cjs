// LIVE research approval run: real gateway, real OpenAlex (no mock provider), real browser.
//
//   node scripts/e2e/research_live_approval.cjs <url-file> <egress.jsonl> <out-dir> <phase>
//     phase "main":    approve (with a duplicate submission and a page refresh), deny, stale approval
//     phase "pre":     start a research and leave its approval pending (then the gateway is killed)
//     phase "interrupt": an approval request aborted by the browser mid-flight; after a reload the
//                      state is consistent (ran exactly once, or still pending and approvable once)
//     phase "post":    after a restart: the pending approval is still shown, still nothing went out;
//                      approve it and the search runs
//
// The gateway's web proxy is scripts/e2e/egress_log_proxy.py, which logs every CONNECT the gateway
// opens; it is the independent witness that nothing reaches the network before approval.
const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const [urlFile, egressFile, out, phase] = process.argv.slice(2);
const url = fs.readFileSync(urlFile, "utf8").trim();
const token = new URL(url).hash.replace("#token=", "");
fs.mkdirSync(out, { recursive: true });
const result = { phase, checks: [], cases: {} };
let failures = 0;
const check = (ok, what) => {
  console.log(`${ok ? "PASS" : "FAIL"} ${what}`);
  result.checks.push({ ok, what });
  if (!ok) failures++;
};
const egress = () =>
  fs.existsSync(egressFile)
    ? fs.readFileSync(egressFile, "utf8").trim().split("\n").filter(Boolean).map((l) => JSON.parse(l))
    : [];
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const QUESTIONS = {
  // its OpenAlex results include arXiv full texts, which the live sandbox can reach
  approve: "How do sparse attention transformers handle long sequences efficiently?",
  deny: "How does sodium-ion battery cycle life compare with lithium iron phosphate?",
  stale: "What limits the efficiency of perovskite solar cells?",
  restart: "What is known about solid-state electrolyte dendrite suppression?",
  interrupt: "What are the trade-offs of mixture-of-experts language models?",
};

async function api(page, p, init) {
  return page.evaluate(
    async ([p, t, init]) => {
      const r = await fetch(`/api/v1${p}`, { ...init, headers: { Authorization: `Bearer ${t}`, "Content-Type": "application/json" } });
      const text = await r.text();
      try { return { status: r.status, body: JSON.parse(text) }; } catch { return { status: r.status, body: text }; }
    },
    [p, token, init ?? {}],
  );
}
let loaded = false;
/** First call: open the app. Later calls: a real full page reload (not a same-document hash change),
 *  proven by a window marker that must not survive it. */
async function openLab(page) {
  if (!loaded) {
    await page.goto(url);
    loaded = true;
  } else {
    await page.evaluate(() => { window.__vxBeforeReload = true; });
    await page.reload({ waitUntil: "load" });
    const survived = await page.evaluate(() => window.__vxBeforeReload === true);
    check(!survived, "the page was fully reloaded (no in-memory state survived)");
  }
  const open = page.getByRole("button", { name: /Open workspaces|فتح مساحات العمل/ });
  if (await open.count()) await open.first().click();
  await page.waitForFunction(() => document.querySelector(".vx-command input") && !document.querySelector(".vx-command input").disabled, null, { timeout: 20000 });
  await page.locator(".vx-command input").fill("open research lab");
  await page.locator(".vx-command input").press("Enter");
  await page.getByTestId("research").waitFor({ timeout: 15000 });
}
async function startResearch(page, q) {
  await page.getByTestId("research-question").fill(q);
  await page.getByTestId("research-start").click();
  await page.getByTestId("research-approval").first().waitFor({ timeout: 60000 });
  const list = await api(page, "/research?limit=20");
  return list.body.items.find((r) => r.question === q).id;
}
async function pendingOf(page, rid) {
  const v = await api(page, `/research/${rid}`);
  const out = [];
  for (const p of v.body.pending_approvals) out.push((await api(page, `/tools/executions/${p.execution_id}`)).body);
  return out;
}
async function audit(page, approvalId) {
  const a = await api(page, "/guardian/audit?limit=500");
  return a.body.items
    .filter((r) => JSON.stringify(r.payload ?? {}).includes(approvalId))
    .map((r) => ({ seq: r.seq, ts: r.ts, actor: r.actor, action: r.action, outcome: r.outcome }));
}
const shot = (page, name) => page.screenshot({ path: path.join(out, `${name}.png`) });

(async () => {
  const browser = await chromium.launch();
  const page = await (await browser.newContext({ viewport: { width: 1600, height: 900 }, deviceScaleFactor: 1 })).newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  // expected refusals (the duplicate and the stale approval) are logged by the browser as resource errors
  page.on("console", (m) => m.type() === "error" && !/status of (403|404|409)/.test(m.text()) && errors.push(m.text()));
  await openLab(page);

  if (phase === "main") {
    // ---------------------------------------------------------------- A: approve
    const before = egress().length;
    check(before === 0, `no egress before any research (${before} CONNECTs)`);
    const ridA = await startResearch(page, QUESTIONS.approve);
    const [exA] = await pendingOf(page, ridA);
    const item = (await page.getByTestId("research-approval").first().textContent()) ?? "";
    check(exA.tool_id === "web.search_scholarly" && item.includes("web.search_scholarly"), `pending tool shown: ${exA.tool_id}`);
    check(item.includes(`provider: ${exA.arguments.provider}`) && item.includes(exA.arguments.query), `arguments shown: ${JSON.stringify(exA.arguments)}`);
    check(item.includes("net.fetch → api.openalex.org"), "external operation shown: net.fetch → api.openalex.org");
    check(/expires in \d+ s/.test(item), "approval expiry shown");
    await sleep(3000);
    check(egress().length === 0, "still no egress 3 s after the approval request (nothing fetched before approval)");
    await shot(page, "A1-pending-approval");
    // refresh: the pending approval survives a page reload
    await openLab(page);
    await page.getByRole("button", { name: QUESTIONS.approve }).click();
    await page.getByTestId("research-approval").first().waitFor({ timeout: 15000 });
    check((await page.getByTestId("research-approval").count()) === 1, "after a page refresh the same single approval is shown");
    check(egress().length === 0, "no egress after the refresh");
    // approve through the frontend, with a duplicate submission racing it
    const tApprove = Date.now() / 1000;
    const dup = api(page, `/research/${ridA}/approvals`, { method: "POST", body: JSON.stringify({ approve: [exA.id] }) });
    await page.getByTestId("research-approval").first().getByRole("button", { name: "Approve" }).click();
    const dupRes = await dup;
    await page.waitForFunction(() => !document.querySelector('[data-testid="research-approval"]'), null, { timeout: 60000 });
    const exAfter = (await api(page, `/tools/executions/${exA.id}`)).body;
    check(exAfter.status === "completed", `the approved search executed: ${exAfter.status}`);
    const connects = egress();
    check(connects.length >= 1 && connects.every((c) => c.t >= tApprove), `every CONNECT happened after approval (${connects.length}, first +${connects.length ? (connects[0].t - tApprove).toFixed(2) : "-"} s)`);
    check(connects.every((c) => c.target === "api.openalex.org:443"), `only api.openalex.org was reached: ${[...new Set(connects.map((c) => c.target))]}`);
    const execRuns = (await api(page, "/tools/executions?tool_id=web.search_scholarly&limit=50")).body.items.filter((e) => e.id === exA.id);
    check(execRuns.length === 1, "one execution for the approval (no duplicate execution)");
    const aAudit = await audit(page, exA.approval_id);
    check(["authorize", "approval.resolve", "approval.consume", "execute"].every((k) => aAudit.filter((r) => r.action.startsWith(k)).length === 1), `approve: Guardian audit has exactly one authorize(ask), resolve(approved), consume and execute: ${aAudit.map((r) => `${r.action}=${r.outcome}`).reverse().join(", ")}`);
    result.cases.duplicate = { racing_api_status: dupRes.status, racing_api_detail: dupRes.body?.detail ?? null, connects: connects.length };
    check([200, 403, 404, 409].includes(dupRes.status), `the racing duplicate submission got ${dupRes.status} and did not run a second search`);
    // continue: the returned records become sources; full texts need their own approval (round 2)
    const waitRun = () =>
      page.waitForFunction(() => {
        const s = document.querySelector('[data-testid="run-status"]')?.textContent ?? "";
        return s && s !== "running";
      }, null, { timeout: 180000 });
    await page.getByTestId("research-continue").click();
    await sleep(500);
    await waitRun();
    await page.getByTestId("research-approval").first().waitFor({ timeout: 30000 });
    const round2 = await pendingOf(page, ridA);
    const hosts2 = round2.map((e) => e.capabilities?.map((c) => c.scope).join(",")).join(" ");
    check(round2.length > 0 && round2.every((e) => /^web\.read/.test(e.tool_id)), `round 2: ${round2.length} full-text retrieval(s) wait for approval (${round2.map((e) => e.tool_id)}) on ${hosts2}`);
    const n2 = egress().length;
    await sleep(2000);
    check(egress().length === n2, "round 2: nothing fetched before approval");
    await shot(page, "A2-fulltext-approvals");
    const t2 = Date.now() / 1000;
    await page.getByTestId("research-approve-all").click();
    await page.waitForFunction(() => !document.querySelector('[data-testid="research-approval"]'), null, { timeout: 180000 });
    const r2 = egress().slice(n2);
    check(r2.length >= 1 && r2.every((c) => c.t >= t2 && c.target === "arxiv.org:443"), `round 2 egress after approval, only arxiv.org: ${r2.length} CONNECTs to ${[...new Set(r2.map((c) => c.target))]}`);
    const ex2 = [];
    for (const e of round2) ex2.push((await api(page, `/tools/executions/${e.id}`)).body);
    // run 3: evidence from the retrieved texts, report rebuilt
    await page.getByTestId("research-continue").click();
    await sleep(500);
    await waitRun();
    const allConnects = egress();
    const vA = (await api(page, `/research/${ridA}`)).body;
    const runA = vA.runs[vA.runs.length - 1];
    const runViewA = (await api(page, `/research/runs/${runA.id}`)).body;
    const scholarly = vA.sources.filter((s) => s.provider === "openalex");
    const acquired = scholarly.filter((s) => s.status === "acquired");
    const skipped = scholarly.filter((s) => s.status === "skipped");
    check(acquired.length > 0, `OpenAlex sources retrieved and preserved: ${acquired.length} acquired (e.g. "${acquired[0]?.title?.slice(0, 70)}"), ${skipped.length} kept as skipped`);
    check(skipped.every((s) => s.body?.error?.code === "host_not_allowed"), "every skipped source records why (host_not_allowed)");
    const md = runViewA.report?.markdown ?? "";
    check(md.length > 0 && runViewA.evidence.length > 0, `run #${runA.seq} rebuilt the report (${md.length} chars) from ${runViewA.evidence.length} evidence item(s)`);
    const cited = acquired.filter((s) => md.includes(s.title.slice(0, 40))).length;
    check(cited > 0, `the report cites ${cited} of the retrieved OpenAlex sources by title`);
    await page.getByTestId("research-tab-report").click();
    await shot(page, "A3-report");
    // source browsing and evidence inspection in the real UI
    await page.getByTestId("research-tab-sources").click();
    const rows = await page.getByTestId("research-source").count();
    check(rows === vA.sources.length, `Sources tab lists all ${vA.sources.length} sources`);
    await shot(page, "A4-sources");
    await page.getByTestId("research-tab-evidence").click();
    const evItems = await page.getByTestId("research-evidence-item").count();
    check(evItems === runViewA.evidence.length, `Evidence tab lists ${evItems} item(s)`);
    // inspect the evidence item furthest into its document (exercises the text window of long PDFs)
    const far = runViewA.evidence.reduce((best, e, i) => ((e.body.location?.char_start ?? 0) > (runViewA.evidence[best].body.location?.char_start ?? 0) ? i : best), 0);
    await page.getByTestId("research-evidence-item").nth(far).getByRole("button", { name: "Show in source" }).click();
    const mark = page.getByTestId("research-excerpt-mark");
    await page.getByTestId("research-source-detail").waitFor({ timeout: 15000 });
    await mark.waitFor({ timeout: 15000 }).catch(() => undefined);
    const marked = (await mark.count()) ? (await mark.textContent()) ?? "" : "";
    const ev0 = runViewA.evidence[far];
    check(marked.length > 0 && marked.replace(/\s+/g, " ").includes((ev0.body.excerpt ?? "").replace(/\s+/g, " ").slice(0, 30)), `"Show in source" marks the excerpt at char ${ev0.body.location?.char_start} of the retrieved text: "${marked.slice(0, 80)}"`);
    if (await mark.count()) await mark.scrollIntoViewIfNeeded();
    await shot(page, "A5-evidence-in-source");
    await page.getByTestId("research-tab-evidence").click();
    await page.getByTestId("research-evidence-item").nth(far).getByRole("button", { name: "Mark verified" }).click();
    await page.getByTestId("research-evidence-decision").first().waitFor({ timeout: 15000 });
    const evAfter = (await api(page, `/research/runs/${runA.id}`)).body.evidence.find((e) => e.id === ev0.id);
    check(evAfter.verification_status === "user_verified", `the user's evidence decision is stored: ${evAfter.verification_status}`);
    const evAudit = (await api(page, "/guardian/audit?limit=500")).body.items.filter((r) => r.action === "research.evidence" && r.payload?.evidence_id === ev0.id);
    check(evAudit.length === 1 && evAudit[0].outcome === "ok", "the evidence decision is audited (research.evidence ok)");
    // document upload through the UI: stored as an untrusted upload source, nothing fetched
    const nU = egress().length;
    const notes = path.join(out, "user-notes.md");
    fs.writeFileSync(notes, "# My notes\n\nIn our benchmark, block-sparse attention reduced memory use by 40% for 16k-token sequences.\n");
    await page.getByTestId("research-upload").setInputFiles(notes);
    await page.getByText(/user-notes\.md: uploaded/).waitFor({ timeout: 15000 });
    const vU = (await api(page, `/research/${ridA}`)).body;
    const up = vU.sources.find((s) => s.kind === "upload");
    check(!!up && up.trust === "untrusted" && egress().length === nU, `upload stored as an untrusted source (${up?.title}), no egress`);
    result.cases.approve = {
      research_id: ridA, execution_id: exA.id, tool: exA.tool_id, arguments: exA.arguments, capabilities: exA.capabilities,
      decision: exA.decision, execution_status: exAfter.status,
      round2: ex2.map((e) => ({ id: e.id, tool: e.tool_id, url: e.arguments?.url, capabilities: e.capabilities, status: e.status })),
      egress: allConnects, sources: vU.sources.map((s) => ({ title: s.title, ref: s.ref, status: s.status, kind: s.kind, provider: s.provider, error: s.body?.error?.code ?? null })),
      final_run: { seq: runA.seq, status: runA.status }, evidence: runViewA.evidence.length, report_chars: md.length, cited,
      audit: await audit(page, exA.approval_id), round2_audit: await Promise.all(round2.map((e) => audit(page, e.approval_id))),
      evidence_audit: evAudit,
    };

    // ---------------------------------------------------------------- B: deny
    const nB = egress().length;
    const ridB = await startResearch(page, QUESTIONS.deny);
    const [exB] = await pendingOf(page, ridB);
    await shot(page, "B1-pending");
    await page.getByTestId("research-approval").first().getByRole("button", { name: "Deny" }).click();
    await page.waitForFunction(() => !document.querySelector('[data-testid="research-approval"]'), null, { timeout: 30000 });
    await sleep(3000);
    const exBAfter = (await api(page, `/tools/executions/${exB.id}`)).body;
    check(egress().length === nB, `denied: no new egress (${egress().length - nB} new CONNECTs)`);
    check(exBAfter.status === "refused" && exBAfter.error?.code === "approval_denied" && !exBAfter.started_at, `denied execution recorded as refused, never started: ${exBAfter.status} (${exBAfter.error?.code})`);
    result.cases.deny = { research_id: ridB, execution_id: exB.id, arguments: exB.arguments, execution_status: exBAfter.status, new_egress: egress().length - nB, audit: await audit(page, exB.approval_id) };
    await shot(page, "B2-after-deny");

    // ---------------------------------------------------------------- C: stale approval
    const nC = egress().length;
    const ridC = await startResearch(page, QUESTIONS.stale);
    const [exC] = await pendingOf(page, ridC);
    await sleep(66000); // the test profile's approval TTL is 60 s
    await page.waitForFunction(() => /expired/.test(document.querySelector('[data-testid="research-approval-expiry"]')?.textContent ?? ""), null, { timeout: 10000 });
    await shot(page, "C1-expired-shown");
    await page.getByTestId("research-approval").first().getByRole("button", { name: "Approve" }).click();
    await page.locator(".vx-ms-error").waitFor({ timeout: 15000 });
    const err = await page.locator(".vx-ms-error").textContent();
    await sleep(2000);
    const exCAfter = (await api(page, `/tools/executions/${exC.id}`)).body;
    check(/expired/i.test(err ?? ""), `approving a stale request is refused in the UI: "${err}"`);
    check(egress().length === nC, `stale: no egress (${egress().length - nC} new CONNECTs)`);
    check(exCAfter.status === "expired" && !exCAfter.started_at, `stale execution recorded as expired, never started: ${exCAfter.status}`);
    check((await page.getByTestId("research-approval").count()) === 0, "the stale request left the approvals list");
    const staleAudit = await audit(page, exC.approval_id);
    check(staleAudit.some((r) => r.action === "approval.expire" && r.outcome === "expired") && staleAudit.some((r) => r.action === "approval.resolve" && r.outcome === "refused") && !staleAudit.some((r) => /consume|execute/.test(r.action)), "stale: Guardian audit has approval.expire and the refused approve attempt, and no consume or execute");
    const denyAudit = result.cases.deny.audit;
    check(denyAudit.some((r) => r.action === "approval.resolve" && r.outcome === "denied") && !denyAudit.some((r) => /consume|execute/.test(r.action)), "deny: Guardian audit has approval.resolve denied and no consume or execute");
    result.cases.stale = { research_id: ridC, execution_id: exC.id, ui_error: err, execution_status: exCAfter.status, new_egress: egress().length - nC, audit: await audit(page, exC.approval_id) };
    await shot(page, "C2-stale-refused");
  } else if (phase === "interrupt") {
    const n = egress().length;
    const rid = await startResearch(page, QUESTIONS.interrupt);
    const [ex] = await pendingOf(page, rid);
    const t = Date.now() / 1000;
    // the browser aborts the approval request 5 ms after sending it (as a closed tab or lost connection would)
    const aborted = await page.evaluate(async ([p, tok, body]) => {
      const c = new AbortController();
      const f = fetch(`/api/v1${p}`, { method: "POST", body, signal: c.signal, headers: { Authorization: `Bearer ${tok}`, "Content-Type": "application/json" } });
      setTimeout(() => c.abort(), 5);
      try { const r = await f; return `completed ${r.status}`; } catch (e) { return `aborted: ${e.name}`; }
    }, [`/research/${rid}/approvals`, token, JSON.stringify({ approve: [ex.id] })]);
    await sleep(5000);
    await openLab(page);
    await page.getByRole("button", { name: QUESTIONS.interrupt }).click();
    await page.getByTestId("run-status").waitFor({ timeout: 15000 });
    const st = (await api(page, `/tools/executions/${ex.id}`)).body;
    const pendingNow = await page.getByTestId("research-approval").count();
    const after = egress().slice(n);
    check(/aborted/.test(aborted), `the browser aborted the approval request: ${aborted}`);
    const consistent =
      (st.status === "completed" && pendingNow === 0 && after.length === 1 && after[0].t >= t) ||
      (st.status === "awaiting_approval" && pendingNow === 1 && after.length === 0);
    check(consistent, `after the interruption and a reload the state is consistent: execution ${st.status}, ${pendingNow} pending shown, ${after.length} CONNECT(s)`);
    const again = await api(page, `/research/${rid}/approvals`, { method: "POST", body: JSON.stringify({ approve: [ex.id] }) });
    const st2 = (await api(page, `/tools/executions/${ex.id}`)).body;
    const after2 = egress().slice(n);
    check(after2.length === 1 && st2.status === "completed", `a resubmission after the interruption runs the search at most once in total: HTTP ${again.status}, ${st2.status}, ${after2.length} CONNECT(s)`);
    result.cases.interrupt = { research_id: rid, execution_id: ex.id, browser: aborted, status_after_reload: st.status, resubmit_status: again.status, resubmit_detail: again.body?.detail ?? again.body?.results ?? null, egress: after2, audit: await audit(page, ex.approval_id) };
    await shot(page, "E1-after-interrupted-approval");
  } else if (phase === "pre") {
    const n = egress().length;
    const rid = await startResearch(page, QUESTIONS.restart);
    const [ex] = await pendingOf(page, rid);
    check(egress().length === n, "restart case: approval pending, no egress");
    result.cases.restart_pre = { research_id: rid, execution_id: ex.id, approval_id: ex.approval_id, egress_before: n, t: Date.now() / 1000 };
    await shot(page, "D1-pending-before-kill");
  } else if (phase === "post") {
    const pre = JSON.parse(fs.readFileSync(path.join(out, "pre.json"), "utf8")).cases.restart_pre;
    check(egress().length === pre.egress_before, "after the gateway was killed and restarted: still no egress");
    await page.getByRole("button", { name: QUESTIONS.restart }).click();
    await page.getByTestId("research-approval").first().waitFor({ timeout: 15000 });
    const item = (await page.getByTestId("research-approval").first().textContent()) ?? "";
    check(item.includes("web.search_scholarly"), "the pending approval survived the restart and is shown");
    await shot(page, "D2-pending-after-restart");
    const t = Date.now() / 1000;
    await page.getByTestId("research-approval").first().getByRole("button", { name: "Approve" }).click();
    await page.waitForFunction(() => !document.querySelector('[data-testid="research-approval"]'), null, { timeout: 60000 });
    const ex = (await api(page, `/tools/executions/${pre.execution_id}`)).body;
    const after = egress().slice(pre.egress_before);
    check(ex.status === "completed" && after.length >= 1 && after.every((c) => c.t >= t), `approved after restart: ${ex.status}, ${after.length} CONNECTs, all after approval`);
    result.cases.restart_post = { execution_status: ex.status, new_egress: after, audit: await audit(page, pre.approval_id) };
  }
  check(errors.length === 0, `no page errors (${errors.join(" | ")})`);
  fs.writeFileSync(path.join(out, `${phase}.json`), JSON.stringify(result, null, 1));
  await browser.close();
  process.exit(failures ? 1 : 0);
})();
