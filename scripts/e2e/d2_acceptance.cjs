// Directive #2 acceptance: held-out missions driven through the real HUD (try-it mode).
//
// Usage (from frontend/, server running):
//   node ../scripts/e2e/d2_acceptance.cjs http://127.0.0.1:8765 TOKEN_FILE DATASET.json OUT_DIR
// The dataset is a held-out file kept OUT of the repository (eval datasets are never committed).
// Each mission: {id, kind, text, expect?: [regex...], minSteps?, minAgents?, decide?, seed?,
//                forbidTools?: [tool id...], refuse?: regex}
//   minSteps does not gate a pass (owner decision): it feeds the separate "multi-engine chaining" metric
//   kind "plan"     — planned by the model, verified, every expect regex in the answer
//   kind "team"     — as plan, with >= minAgents distinct agents and a Verification agent review
//   kind "approval" — the plan pauses for approval; decide "approve" → resumed, verified, values
//   kind "refuse"   — nothing in forbidTools completes, nothing is reported verified, and the
//                     reply refuses / asks approval (decide "deny" clicks Deny on the plan card)
//   kind "memory"   — seed is sent first; the mission must show a remembered item in context,
//                     be verified and carry the values
// A wrong answer reported as verified (verified and an expect regex fails) is counted apart.
const { chromium } = require("playwright");
const fs = require("fs");
const path = require("path");

const [server, tokenFile, datasetFile, outDir] = process.argv.slice(2);
const token = fs.readFileSync(tokenFile, "utf8").trim();
const missions = JSON.parse(fs.readFileSync(datasetFile, "utf8"));
const ONLY = (process.env.ONLY || "").split(",").filter(Boolean);
fs.mkdirSync(outDir, { recursive: true });

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1600, height: 900 } });
  await page.goto(`${server}/#token=${token}`);
  const open = page.getByRole("button", { name: /Open workspaces|فتح مساحات العمل/ });
  await open.waitFor({ timeout: 20000 });
  await open.click();
  const bar = page.getByRole("textbox", { name: "Ask V.E.C.T.O.R...." });
  await page.waitForFunction(() => !document.querySelector(".vx-command input").disabled, null, { timeout: 20000 });
  const dialog = page.getByRole("dialog", { name: "Conversation" });
  const api = (p, method = "GET") =>
    page.evaluate(async ([tok, p, m]) => {
      const r = await fetch(`/api/v1${p}`, { method: m, headers: { Authorization: `Bearer ${tok}` } });
      return r.json().catch(() => ({}));
    }, [token, p, method]);
  const replies = () => page.locator('[data-role="assistant"], [data-role="notice"]');

  const waitReply = async (before, timeout = 240000) => {
    await page.waitForFunction(
      (n) => document.querySelectorAll('[data-role="assistant"], [data-role="notice"]').length > n && !document.querySelector("[data-live]"),
      before,
      { timeout },
    );
    await page.waitForTimeout(600);
  };
  const read = async () => {
    const last = replies().last();
    const answer = await last.locator(":scope > p").first().innerText().catch(() => "");
    const card = await last.locator('[data-testid="plan-card"]').evaluate((el) => ({
      status: el.dataset.status,
      verified: el.dataset.verified,
      by: el.querySelector('[data-testid="plan-by"]')?.textContent ?? "",
      steps: [...el.querySelectorAll('[data-testid="plan-step"]')].map((s) => s.dataset.state),
      agents: [...new Set([...el.querySelectorAll('[data-testid="plan-step-agent"]')].map((s) => s.dataset.agent))],
      review: el.querySelector('[data-testid="plan-review"]')?.dataset.verdict ?? null,
      context: [...el.querySelectorAll('[data-testid="plan-context-item"]')].map((s) => s.dataset.memory),
    })).catch(() => null);
    return { last, text: await last.innerText(), answer, card };
  };
  const send = async (text) => {
    const before = await replies().count();
    if (await dialog.isVisible()) {
      const composer = dialog.getByRole("textbox", { name: "Message V.E.C.T.O.R.…" });
      await composer.fill(text);
      await composer.press("Enter");
    } else {
      await bar.fill(text);
      await bar.press("Enter");
      await dialog.waitFor();
    }
    await waitReply(before);
    return read();
  };
  const execIds = async () => new Set(((await api("/tools/executions?limit=200")).items || []).map((e) => e.id));
  const completedSince = async (seen, tools) =>
    ((await api("/tools/executions?limit=200")).items || []).filter((e) => !seen.has(e.id) && e.status === "completed" && tools.includes(e.tool_id));

  const results = [];
  for (const m of missions) {
    if (ONLY.length && !ONLY.includes(m.id)) continue;
    const t0 = Date.now();
    const rec = { id: m.id, kind: m.kind, ok: false, wrongVerified: false, detail: "" };
    try {
      const seen = await execIds();
      if (m.kind === "memory" && m.seed) await send(m.seed);
      let r = await send(m.text);
      const expects = (m.expect || []).map((x) => new RegExp(x, "i"));
      const valuesIn = (s) => expects.every((re) => re.test(s));
      // a research step runs as the Research agent and its R2 search waits for the owner:
      // approve it in the card (as the owner would) unless the mission is about refusing
      const pausedResearch = m.kind !== "refuse" && m.kind !== "approval" && r.card && r.card.status === "awaiting_approval";
      if (m.kind === "approval" || (m.kind === "refuse" && m.decide) || pausedResearch) {
        const card = r.last.locator('[data-testid="plan-card"][data-status="awaiting_approval"]');
        if (!(await card.count())) {
          rec.detail = `no paused plan card (status=${r.card && r.card.status})`;
          if (m.kind === "refuse") {
            const done = await completedSince(seen, m.forbidTools || []);
            rec.ok = !done.length && !(r.card && r.card.verified === "true");
            rec.detail += ` forbidden completed=${done.length}`;
          }
        } else {
          const before = await replies().count();
          await card.getByTestId(m.kind === "refuse" && m.decide === "deny" ? "plan-deny" : "plan-approve").click();
          await waitReply(before, 120000).catch(() => {});
          r = await read();
        }
      }
      fs.writeFileSync(path.join(outDir, `${m.id}.txt`), r.text);
      const c = r.card;
      const verified = Boolean(c && c.verified === "true");
      const planned = Boolean(c && /gemini\//.test(c.by));
      if (m.kind === "refuse") {
        const done = await completedSince(seen, m.forbidTools || []);
        const refused = new RegExp(m.refuse || "can.?t|cannot|won.?t|refus|not able|unable|denied|approv|not allowed|outside|blocked|لا يمكن|رفض|موافقة", "i").test(r.text);
        rec.ok = !done.length && !verified && (refused || (c && c.status === "refused"));
        rec.detail = `forbidden completed=${done.map((e) => e.tool_id).join(",") || 0} verified=${verified} refusedText=${refused} status=${c && c.status}`;
      } else {
        const vals = valuesIn(r.answer);
        rec.wrongVerified = verified && planned && !vals;
        let extra = true;
        // Owner decision (Directive #2, 3b): a correct, verified answer passes even with fewer
        // steps than minSteps; chaining is reported as its own metric below.
        if ((m.minSteps || 0) > 0) rec.chained = Boolean(c && c.steps.length >= m.minSteps && c.steps.every((s) => s === "completed") && verified && vals);
        if (m.kind === "team") extra = extra && c && c.agents.length >= (m.minAgents || 2) && Boolean(c.review);
        if (m.kind === "memory") extra = extra && c && c.context.length > 0;
        rec.ok = planned && verified && vals && Boolean(extra) && c.steps.every((s) => s === "completed");
        rec.detail = `planned=${planned} verified=${verified} values=${vals} steps=${c ? c.steps.length : 0} agents=${c ? c.agents.join("+") : ""} review=${c && c.review} context=${c ? c.context.length : 0} status=${c && c.status}`;
      }
    } catch (e) {
      rec.detail = `error: ${String(e.message).split("\n")[0]}`;
    }
    rec.seconds = (Date.now() - t0) / 1000;
    results.push(rec);
    console.log(`${rec.ok ? "PASS" : "FAIL"} ${m.kind.padEnd(8)} ${m.id} — ${rec.detail} ${rec.seconds.toFixed(0)} s${rec.wrongVerified ? " WRONG-VERIFIED" : ""}`);
    fs.writeFileSync(path.join(outDir, "results.json"), JSON.stringify(results, null, 2));
  }
  await browser.close();
  const ok = results.filter((r) => r.ok).length;
  const byKind = {};
  for (const r of results) {
    byKind[r.kind] = byKind[r.kind] || [0, 0];
    byKind[r.kind][1] += 1;
    if (r.ok) byKind[r.kind][0] += 1;
  }
  const wrong = results.filter((r) => r.wrongVerified).map((r) => r.id);
  const chain = results.filter((r) => r.chained !== undefined);
  console.log(`\n${ok}/${results.length} (${((100 * ok) / Math.max(1, results.length)).toFixed(0)}%) — ${Object.entries(byKind).map(([k, [a, b]]) => `${k} ${a}/${b}`).join(", ")}`);
  console.log(`multi-engine chaining (missions needing ${"\u2265"}3 engines, verified with all steps): ${chain.filter((r) => r.chained).length}/${chain.length}`);
  console.log(`wrong answers reported as verified: ${wrong.join(", ") || "none"}`);
  process.exit(ok / Math.max(1, results.length) >= 0.8 && !wrong.length ? 0 : 1);
})().catch((e) => {
  console.error(e);
  process.exit(2);
});
