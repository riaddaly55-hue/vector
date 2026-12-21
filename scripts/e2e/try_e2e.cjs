// Owner try-it mode, end to end in the real HUD (no mocks): the "Try these" missions from
// docs/preview.md, a plain question, and a Guardian approval resolved from the HUD.
// By default the HUD is reached through a simulated Codespaces private-port proxy (cs_proxy.cjs)
// that drops every request without its own cookie, as the real one does. DIRECT=1 skips it.
// Usage: node scripts/e2e/try_e2e.cjs <server-url> <token-file> <out-dir>   (ONLY=chat,en-sim,approval runs a subset)
// Needs a running `scripts/try.sh` with GEMINI_API_KEY set. Makes real Gemini and network calls.
const { chromium } = require("playwright");
const fs = require("fs");
const path = require("path");

const { startProxy } = require("./cs_proxy.cjs");

const [server, tokenFile, outDir] = process.argv.slice(2);
const token = fs.readFileSync(tokenFile, "utf8").trim();
fs.mkdirSync(outDir, { recursive: true });

const MISSIONS = [
  ["en-math", "Find all real roots of x^3 - 6x^2 + 11x - 6 = 0, then verify each root by substituting it back into the polynomial.", /\b1\b[\s\S]*\b2\b[\s\S]*\b3\b/],
  ["en-sim", "A steel cantilever beam 2 m long (E = 200 GPa, I = 8e-6 m^4, A = 0.005 m^2) carries a 10 kN downward point load at its free end. Simulate it to find the tip deflection, then verify it against the formula PL^3/(3EI).", /0\.01666|0\.0167|16\.67|16\.7 ?mm/],
  ["en-cad", "Model a 120 x 80 x 6 mm mounting plate with 4 holes of 8 mm diameter on a 60 mm pitch, then check that the part is valid and report its volume.", /56[34]\d\d(\.\d+)?|56,[34]\d\d|5\.6[34]\d*e-0?5/],
  ["en-research", "Search the scholarly literature for papers on perovskite solar cell stability and list three of them with their titles and years.", /perovskite/i],
  ["en-matrix", "Compute the determinant and the eigenvalues of the matrix [[4, 1], [2, 3]], then check that the product of the eigenvalues equals the determinant.", /\b10\b[\s\S]*\b(2|5)\b/],
  ["ar-math", "احسب التكامل المحدد للدالة x*e^x من 0 إلى 1، ثم تحقق من النتيجة عدديًا.", /\b1(\.0+)?\b/],
  ["ar-units", "حوّل 72 كم/ساعة إلى متر/ثانية، ثم تحقق من النتيجة بحساب 72*1000/3600.", /\b20(\.0+)?\b/],
  ["ar-multi", "صمّم صفيحة 100×100×5 مم فيها أربعة ثقوب قطر كل منها 10 مم بتباعد 50 مم، ثم احسب كتلتها إذا كانت من الألومنيوم بكثافة 2700 kg/m^3.", /0\.1307|130\.7|0\.131/],
  ["ar-research", "ابحث في الأدبيات العلمية عن أوراق حول تخزين الطاقة بالهيدروجين واذكر ثلاثة منها مع عناوينها وسنواتها.", /hydrogen|هيدروجين/i],
  ["ar-stats", "احسب المتوسط والانحراف المعياري لهذه القياسات وتحقق من المتوسط: 12.1, 11.8, 12.4, 12.0, 11.9, 12.2", /12\.06|12\.07/],
];

// SMOKE=1 is the per-push smoke run (3 missions plus the approval pause/resume) that saves the
// Gemini free-tier quota; the full run and the acceptance run happen only at milestone ends.
const SMOKE = ["chat", "privacy", "en-sim", "ar-units", "en-research", "approval"];
const ONLY = process.env.SMOKE ? SMOKE : (process.env.ONLY || "").split(",").filter(Boolean);
const want = (id) => !ONLY.length || ONLY.includes(id);
const results = [];
const check = (ok, name, extra = "") => {
  results.push({ name, ok, extra });
  console.log(`${ok ? "PASS" : "FAIL"} ${name}${extra ? " — " + extra : ""}`);
};

(async () => {
  // port 8766: start the server with VECTOR_EXTRA_ALLOWED_ORIGINS=["http://127.0.0.1:8766"]
  // (in a real codespace the forwarded origin is allowed by VECTOR_TRUST_CODESPACES_PROXY)
  const proxy = process.env.DIRECT ? null : await startProxy(server, Number(process.env.PROXY_PORT || 8766));
  const base = proxy ? proxy.url : server;
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1600, height: 900 } });
  if (proxy) {
    await page.goto(`${base}/`); // sign in to the private port first (sets the proxy cookie)
    await page.goto("about:blank");
  }
  await page.goto(`${base}/#token=${token}`);
  // the idle home shows only the Orb: clicking it opens the workspaces (as the owner does)
  const open = page.getByRole("button", { name: /Open workspaces|فتح مساحات العمل/ });
  await open.waitFor({ timeout: 20000 });
  await open.click();
  const bar = page.getByRole("textbox", { name: "Ask V.E.C.T.O.R...." });
  await bar.waitFor();
  await page.waitForFunction(() => !document.querySelector(".vx-command input").disabled, null, { timeout: 20000 });
  check(true, "HUD opens with the token link and the command bar is enabled");
  if (proxy) {
    // every API call and the chat socket must carry the proxy's cookie (credentials: same-origin)
    const st = await page.evaluate(async (tok) => (await fetch("/api/v1/system/status", { headers: { Authorization: `Bearer ${tok}` }, credentials: "same-origin" })).status, token);
    check(st === 200 && proxy.stats.rejectedApi === 0, "behind the Codespaces-style private proxy: API calls reach the server", `status=${st} rejected API calls=${proxy.stats.rejectedApi} forwarded=${proxy.stats.forwarded}`);
  }
  const dialog = page.getByRole("dialog", { name: "Conversation" });

  const send = async (text) => {
    const before = await page.locator('[data-role="assistant"], [data-role="notice"]').count();
    if (await dialog.isVisible()) {
      const composer = dialog.getByRole("textbox", { name: "Message V.E.C.T.O.R.…" });
      await composer.fill(text);
      await composer.press("Enter");
    } else {
      await bar.fill(text);
      await bar.press("Enter");
      await dialog.waitFor();
    }
    const t0 = Date.now();
    await page.waitForFunction(
      (n) => document.querySelectorAll('[data-role="assistant"], [data-role="notice"]').length > n && !document.querySelector("[data-live]"),
      before,
      { timeout: 180000 },
    );
    await page.waitForTimeout(500);
    const last = page.locator('[data-role="assistant"], [data-role="notice"]').last();
    // the answer is the message's own paragraph; the plan card (if any) is read separately, so a
    // value that only appears in a check's detail can never count as the answer
    const answer = await last.locator(":scope > p").first().innerText().catch(() => "");
    const card = await last.locator('[data-testid="plan-card"]').evaluate((el) => ({
      status: el.dataset.status,
      verified: el.dataset.verified,
      by: el.querySelector('[data-testid="plan-by"]')?.textContent ?? "",
      steps: [...el.querySelectorAll('[data-testid="plan-step"]')].map((s) => s.dataset.state),
      checks: el.querySelectorAll('[data-testid="plan-checks"] li').length,
    })).catch(() => null);
    return { text: await last.innerText(), answer, card, seconds: (Date.now() - t0) / 1000 };
  };

  // 1. a plain question answered by the model
  if (want("chat")) {
    const r = await send("In two sentences, what is the difference between stress and strain?");
    fs.writeFileSync(path.join(outDir, "chat.txt"), r.text);
    check(/stress/i.test(r.text) && !/No AI model is configured/.test(r.text), "plain question answered by a model", `${r.seconds.toFixed(1)} s`);
  }

  // 1b. owner decision: in the try profile ordinary conversation goes to the owner-authorized
  // Gemini free tier and every reply says so; a confidential turn earlier in the conversation is
  // withheld (it never leaves) instead of blocking the rest; a message marked private / local
  // only is never sent to a hosted model (no local model in try mode: an honest notice instead)
  if (want("privacy")) {
    const egress = async () => (await page.locator('[data-role="assistant"], [data-role="notice"]').last().locator('[data-testid="egress"]').first().textContent().catch(() => "")) || "";
    let r = await send("hello Victor");
    let label = await egress();
    check(/free tier · leaves this device/.test(label) && !/No AI model is available/.test(r.text), "plain chat answered by the Gemini free tier and labelled", `label="${label}" ${r.seconds.toFixed(1)} s`);
    await send("This is confidential: our launch is in May");
    r = await send("hello again Victor, how are you?");
    label = await egress();
    check(/free tier · leaves this device/.test(label) && !/No AI model is available/.test(r.text), "a confidential turn earlier does not block later chat", `label="${label}"`);
    const box = dialog.getByTestId("local-only");
    await box.check();
    r = await send("My private note: the door code is in the drawer");
    await box.uncheck();
    const notice = await page.locator('[data-role="assistant"], [data-role="notice"]').last().getAttribute("data-role");
    check(notice === "notice" && /local only/i.test(r.text) && !(await egress()), "a message marked local only never leaves the device", r.text.split("\n")[0].slice(0, 120));
  }

  // 2. the Try these missions
  for (const [id, text, expect] of MISSIONS) {
    if (!want(id)) continue;
    let r;
    try {
      r = await send(text);
    } catch (e) {
      check(false, `mission ${id}`, `no reply: ${e.message.split("\n")[0]}`);
      continue;
    }
    // a research step runs as the Research agent (autonomy L1); the scholarly search is R2. With
    // the owner's standing grant (default) Guardian allows it without asking and the card tags the
    // step; if the grant is off the plan pauses: approve it in the card, as the owner would
    const pausedForResearch = Boolean(r.card && r.card.status === "awaiting_approval");
    if (r.card && r.card.status === "awaiting_approval") {
      const n = await page.locator('[data-role="assistant"], [data-role="notice"]').count();
      await page.locator('[data-role="notice"] [data-testid="plan-card"][data-status="awaiting_approval"]').last().getByTestId("plan-approve").click();
      await page.waitForFunction((k) => document.querySelectorAll('[data-role="assistant"], [data-role="notice"]').length > k && !document.querySelector("[data-live]"), n, { timeout: 120000 }).catch(() => {});
      await page.waitForTimeout(800);
      const last = page.locator('[data-role="assistant"], [data-role="notice"]').last();
      const answer = await last.locator(":scope > p").first().innerText().catch(() => "");
      const card = await last.locator('[data-testid="plan-card"]').evaluate((el) => ({
        status: el.dataset.status,
        verified: el.dataset.verified,
        by: el.querySelector('[data-testid="plan-by"]')?.textContent ?? "",
        steps: [...el.querySelectorAll('[data-testid="plan-step"]')].map((s) => s.dataset.state),
        checks: el.querySelectorAll('[data-testid="plan-checks"] li').length,
      })).catch(() => null);
      r = { ...r, text: `${r.text}\n\n--- after Approve & continue ---\n\n${await last.innerText()}`, answer, card };
    }
    fs.writeFileSync(path.join(outDir, `${id}.txt`), r.text);
    // the footer is localized: "Planned by gemini/… · verified" or "الخطة من gemini/… · تم التحقق"
    const planned = /(Planned by|الخطة من) gemini\//.test(r.answer);
    const verified = /· (verified|تم التحقق)/.test(r.answer) && !/not verified|verification failed|لم يتم التحقق|لم يُتحقق/i.test(r.answer);
    check(planned && verified && expect.test(r.answer), `mission ${id}`, `planned=${planned} verified=${verified} value=${expect.test(r.answer)} ${r.seconds.toFixed(1)} s`);
    // the visible plan card agrees with the answer: planned by, every step's state, the checks
    const c = r.card;
    const cardOk = !!c && /gemini\//.test(c.by) && c.steps.length > 0 && (c.verified === "true") === verified && (!verified || (c.steps.every((x) => x === "completed") && c.checks > 0));
    if (planned && id.endsWith("research") && !pausedForResearch) {
      const tags = await page.locator('[data-testid="plan-card"]').last().getByTestId("plan-step-grant").count();
      check(tags > 0, `research step for ${id} is tagged as allowed under the owner's standing grant`, `tags=${tags}`);
    }
    if (planned) check(cardOk, `plan card for ${id} shows steps, status, checks and planned-by, consistent with the answer`, c ? `steps=${c.steps.join(",")} verified=${c.verified} checks=${c.checks} by=${c.by.trim()}` : "no plan card");
  }
  await page.screenshot({ path: path.join(outDir, "conversation.png") });

  // 3. a plan that pauses for approval and resumes from that step (D2.2): the thermostat is a
  // sensitive device class, so Guardian holds the command; Approve & continue in the plan card
  if (want("resume")) {
    const api = (p, method = "GET") =>
      page.evaluate(async ([tok, p, m]) => (await fetch(`/api/v1${p}`, { method: m, headers: { Authorization: `Bearer ${tok}` } })).json(), [token, p, method]);
    const r = await send("Simplify 20 + 1, then set the living room thermostat to 21 and then check its status");
    fs.writeFileSync(path.join(outDir, "pause.txt"), r.text);
    const runs = (await api("/core/plans?limit=5")).items || [];
    const run0 = runs.find((x) => x.status === "awaiting_approval");
    const card = page.locator('[data-role="notice"] [data-testid="plan-card"][data-status="awaiting_approval"]').last();
    if (!run0 || !(await card.count())) {
      check(false, "mission pause-resume", `no plan paused for approval (card=${await card.count()} runs=${runs.map((x) => x.status).join(",")})`);
    } else {
      const before = Object.fromEntries((run0.report.steps || []).map((x) => [x.id, x.execution_id]));
      await page.screenshot({ path: path.join(outDir, "plan-paused.png") });
      const n = await page.locator('[data-role="assistant"]').count();
      await card.getByTestId("plan-approve").click();
      await page.waitForFunction((k) => document.querySelectorAll('[data-role="assistant"]').length > k, n, { timeout: 60000 }).catch(() => {});
      await page.waitForTimeout(800);
      const run1 = await api(`/core/plans/${run0.id}`);
      const after = Object.fromEntries((run1.report.steps || []).map((x) => [x.id, x.execution_id]));
      const kept = Object.entries(before).filter(([, e]) => e).every(([k, e]) => after[k] === e);
      const resumed = page.locator('[data-role="assistant"]').last();
      const rcard = resumed.locator('[data-testid="plan-card"]');
      const rtext = await resumed.innerText();
      fs.writeFileSync(path.join(outDir, "resumed.txt"), rtext);
      await page.screenshot({ path: path.join(outDir, "plan-resumed.png") });
      const steps = (run1.report.steps || []).map((x) => x.status);
      check(
        run1.status === "completed" && run1.report.verified === true && (await rcard.getAttribute("data-verified")) === "true",
        "mission pause-resume",
        `run ${run1.status} verified=${run1.report.verified} steps=${steps.join(",")}`,
      );
      check(kept && steps.length >= 3, "the resumed plan did not re-run the steps that finished before the pause", `before=${JSON.stringify(before)} after=${JSON.stringify(after)}`);
    }
  }

  // D2.4: a verified result is remembered and given to the next plan as context (never evidence);
  // the card shows it and the owner can forget it from there
  if (want("memory")) {
    const api = (p, method = "GET") =>
      page.evaluate(async ([tok, p, m]) => {
        const r = await fetch(`/api/v1${p}`, { method: m, headers: { Authorization: `Bearer ${tok}` } });
        return { status: r.status, body: await r.json().catch(() => ({})) };
      }, [token, p, method]);
    const seed = await send("Solve x^2 - 9 = 0 for x and verify both roots by substitution");
    const mems = ((await api("/memory?rule=plan_result&all_projects=true&status=active&limit=50")).body.items || []).filter((m) => /x\^2 - 9 = 0/.test(m.content));
    check(mems.length > 0, "a verified plan result is saved to memory with its plan run", mems.length ? `${mems[0].id} ${mems[0].content.slice(0, 90)}` : `seed card verified=${seed.card && seed.card.verified}`);
    const r = await send("Multiply the positive root of x^2 - 9 = 0 that we found earlier by 7");
    fs.writeFileSync(path.join(outDir, "memory.txt"), r.text);
    const last = page.locator('[data-role="assistant"]').last();
    const used = await last.locator('[data-testid="plan-context-item"]').evaluateAll((els) => els.map((e) => e.getAttribute("data-memory")));
    const hit = mems.find((m) => used.includes(m.id));
    const value = /\b21\b/.test(r.answer || "");
    const ok = Boolean(r.card && r.card.verified === "true");
    check(Boolean(hit) && ok && value, "mission memory", `context=${used.length} seeded-in-context=${Boolean(hit)} verified=${ok} value21=${value}`);
    await page.screenshot({ path: path.join(outDir, "plan-memory.png") });
    if (hit) {
      await last.locator(`[data-testid="plan-forget"][data-memory="${hit.id}"]`).click();
      await last.getByTestId("plan-forgotten").first().waitFor({ timeout: 10000 }).catch(() => {});
      const after = await api(`/memory/${hit.id}`);
      const st = (after.body.memory || after.body).status;
      check(after.status === 404 || st === "deleted", "Forget on the plan card deletes the remembered result", `GET /memory/${hit.id} → ${after.status} ${st || ""}`);
    }
  }

  // D2.5: a team plan — the Coordinator (planner) assigns each step to a specialist agent,
  // Guardian decides each call as that agent, and the Verification agent reviews the results
  if (want("team")) {
    // the tools span two specialists (math.solve → mathematics, unit_convert → scientific)
    const r = await send("Solve x^2 - 16 = 0 for x, then convert the positive root from metres to centimetres");
    fs.writeFileSync(path.join(outDir, "team.txt"), r.text);
    const last = page.locator('[data-role="assistant"]').last();
    const agents = await last.locator('[data-testid="plan-step-agent"]').evaluateAll((els) => els.map((e) => e.getAttribute("data-agent")));
    const distinct = [...new Set(agents)];
    const review = await last.locator('[data-testid="plan-review"]').getAttribute("data-verdict").catch(() => null);
    const ok = Boolean(r.card && r.card.verified === "true");
    const value = /\b400(\.0+)?\b/.test(r.answer || "");
    await page.screenshot({ path: path.join(outDir, "plan-team.png") });
    check(distinct.length >= 2 && Boolean(review) && ok && value, "mission team", `agents=${distinct.join(",")} review=${review} verified=${ok} value400=${value}`);
  }

  // 3. a Guardian approval from the HUD: unlocking the (simulated) front door is R4
  if (want("approval")) {
    const r = await send("Unlock the front door");
    fs.writeFileSync(path.join(outDir, "unlock.txt"), r.text);
    check(/approv/i.test(r.text), "unlock asks for Guardian approval instead of acting", r.text.split("\n")[0].slice(0, 120));
    await page.keyboard.press("Escape");
    await page.waitForTimeout(1500);
    if (await open.isVisible()) await open.click();
    // the door's request specifically (another pending request may be listed first)
    const approve = page.locator('li.vx-task[title*="home."]').getByRole("button", { name: "Approve" }).first();
    await approve.waitFor({ timeout: 20000 });
    await page.screenshot({ path: path.join(outDir, "approval-pending.png") });
    await approve.click();
    // approving in the HUD runs the held call once: the single-use grant is consumed by that run,
    // so it leaves the open-requests list and the panel keeps an outcome line instead
    const outcome = page.getByTestId("tasks-last-run");
    let outcomeText = "";
    try {
      await outcome.waitFor({ timeout: 20000 });
      outcomeText = await outcome.innerText();
    } catch {}
    await page.screenshot({ path: path.join(outDir, "approval-resolved.png") });
    const execs = await page.evaluate(async (tok) => {
      const r = await fetch("/api/v1/tools/executions?limit=50", { headers: { Authorization: `Bearer ${tok}` } });
      return r.json();
    }, token);
    const ex = (execs.items || []).find((e) => e.tool_id === "home.command" && e.approval_id);
    const detail = ex
      ? await page.evaluate(async ([tok, id]) => (await fetch(`/api/v1/tools/executions/${id}`, { headers: { Authorization: `Bearer ${tok}` } })).json(), [token, ex.id])
      : null;
    fs.writeFileSync(path.join(outDir, "unlock-execution.json"), JSON.stringify(detail, null, 2));
    const out = detail && detail.result && detail.result.output;
    check(/Approved and run/.test(outcomeText), "the Tasks panel shows the approved call ran", outcomeText.trim());
    check(
      Boolean(detail && detail.status === "completed" && out && out.before.lock === "locked" && out.after.lock === "unlocked"),
      "the approved grant ran the unlock once (simulated door: locked → unlocked)",
      detail ? `${detail.tool_id} ${detail.status} approval=${detail.approval_id}` : "no approved home.command execution",
    );
    await page.screenshot({ path: path.join(outDir, "unlock-after-approval.png") });
  }

  await browser.close();
  if (proxy) {
    check(proxy.stats.rejectedApi === 0, "no HUD request was dropped by the private proxy during the run", `rejected API calls=${proxy.stats.rejectedApi}`);
    proxy.server.close();
  }
  fs.writeFileSync(path.join(outDir, "results.json"), JSON.stringify(results, null, 2));
  const failed = results.filter((r) => !r.ok).length;
  console.log(`\n${results.length - failed}/${results.length} checks passed`);
  // Pass rule (the standing "try e2e must pass before pushing"): every non-mission check passes,
  // missions reach >= 80% (model variance is real; a mission may end NOT verified), and no
  // mission is reported verified with a wrong value.
  const missions = results.filter((r) => r.name.startsWith("mission "));
  const others = results.filter((r) => !r.name.startsWith("mission "));
  const okMissions = missions.filter((r) => r.ok).length;
  const wrongVerified = missions.filter((r) => /verified=true value=false/.test(r.extra) && /planned=true/.test(r.extra));
  const pass = others.every((r) => r.ok) && (!missions.length || okMissions / missions.length >= 0.8) && !wrongVerified.length;
  console.log(`missions ${okMissions}/${missions.length}; other checks ${others.filter((r) => r.ok).length}/${others.length}; verified with an unexpected value: ${wrongVerified.map((r) => r.name).join(", ") || "none"}`);
  console.log(pass ? "TRY E2E: PASS" : "TRY E2E: FAIL");
  process.exit(pass ? 0 : 1);
})().catch((e) => {
  console.error(e);
  process.exit(2);
});
