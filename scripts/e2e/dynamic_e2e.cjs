// Browser end-to-end run of a DYNAMIC mission planned by a REAL local language model
// (scripts/e2e/chat_stack.py --mode local --model-context 16384; llama-server serving the model).
//
//   node scripts/e2e/dynamic_e2e.cjs <url-file> [out-dir] [--video] [--second "<objective>"]
//
// Nothing here is mocked: the Core, the Model Router, the local model, Guardian, the Planning agent's
// validator, the Mission Engine, the tool service, the Reality and scientific engines, the Coordinator and
// memory are the real ones. The browser acts as the owner: it approves each model call Guardian asks about
// and each step approval, through the same buttons a person uses. The model is slow on CPU (minutes).
const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const args = process.argv.slice(2);
const flag = (name) => {
  const i = args.indexOf(name);
  return i >= 0 ? args[i + 1] : undefined;
};
const positional = args.filter((a, i) => !a.startsWith("--") && !(i > 0 && args[i - 1] === "--second"));
const [urlFile, out] = positional;
const video = args.includes("--video");
const second = flag("--second");
const url = fs.readFileSync(urlFile, "utf8").trim();
const token = new URL(url).hash.replace("#token=", "");
if (out) fs.mkdirSync(out, { recursive: true });

const OBJECTIVE =
  "mission: Design a two-gear reduction: driver with 20 teeth, driven gear with 50 teeth, module 2 mm, " +
  "driver at 1500 rpm. Build the 3D assembly, simulate the kinematics, and independently check the output " +
  "speed and centre distance.";
const LIMIT_MS = 45 * 60 * 1000;

let failures = 0;
const results = [];
const check = (ok, what) => {
  console.log(`${ok ? "PASS" : "FAIL"} ${what}`);
  results.push({ ok: !!ok, what });
  if (!ok) failures++;
};
const api = (page, p, init) =>
  page.evaluate(
    async ([p, t, init]) => {
      const r = await fetch(p, { ...init, headers: { Authorization: `Bearer ${t}`, "Content-Type": "application/json" } });
      const text = await r.text();
      let body = text;
      try { body = JSON.parse(text); } catch { /* plain text */ }
      return { status: r.status, body };
    },
    [p, token, init ?? {}],
  );
const shot = async (page, name) => out && page.screenshot({ path: path.join(out, `${name}.png`) });
const stamp = () => new Date().toISOString().slice(11, 19);

async function openDashboard(page) {
  const open = page.getByRole("button", { name: /Open workspaces|فتح مساحات العمل/ });
  if (await open.count()) await open.first().click();
  await page.waitForFunction(() => document.querySelector(".vx-command input") && !document.querySelector(".vx-command input").disabled, null, { timeout: 20000 });
}

/** Act as the owner until the planning job settles: approve every model call Guardian asks about. */
async function followPlanning(page, label) {
  const t0 = Date.now();
  let approvals = 0;
  let shotTaken = false;
  while (Date.now() - t0 < LIMIT_MS) {
    const ask = page.getByTestId("approve-model");
    if (await ask.count()) {
      if (!shotTaken) {
        await shot(page, `${label}-1-model-approval`);
        shotTaken = true;
      }
      await ask.first().click();
      approvals++;
      console.log(`${stamp()} approved a model call (${approvals})`);
      await page.waitForTimeout(1500);
      continue;
    }
    const st = await page.getByTestId("mission-planning").getAttribute("data-status").catch(() => null);
    if (st && !["planning", "awaiting_approval"].includes(st)) return { status: st, approvals };
    if (!st && (await page.getByTestId("mission-status").count())) return { status: "planned", approvals };
    await page.waitForTimeout(2000);
  }
  return { status: "timeout", approvals };
}

/** Act as the owner while the mission runs: approve step approvals and the Coordinator's model call. */
async function followMission(page, label) {
  const t0 = Date.now();
  let approvals = 0;
  while (Date.now() - t0 < LIMIT_MS) {
    const model = page.getByTestId("approve-model");
    const step = page.locator('[data-testid^="approve-S"]');
    if (await model.count()) {
      await model.first().click();
      approvals++;
      console.log(`${stamp()} approved the coordinator's model call`);
      await page.waitForTimeout(1500);
      continue;
    }
    if (await step.count()) {
      if (approvals === 0) await shot(page, `${label}-2-step-approval`);
      await step.first().click();
      approvals++;
      console.log(`${stamp()} approved a step`);
      await page.waitForTimeout(1500);
      continue;
    }
    const text = (await page.getByTestId("mission-status").textContent().catch(() => "")) ?? "";
    const done = /^(completed|completed with issues|failed|cancelled)$/.test(text.trim());
    if (done && (await page.getByTestId("mission-outcome").count())) return { status: text.trim(), approvals };
    if (done && Date.now() - t0 > 20 * 60 * 1000) return { status: text.trim(), approvals };
    await page.waitForTimeout(2000);
  }
  return { status: "timeout", approvals };
}

async function runOne(page, objective, label, viaChat) {
  const t0 = Date.now();
  if (viaChat) {
    const bar = page.locator(".vx-command input");
    await bar.fill(objective);
    await bar.press("Enter");
  } else {
    await page.getByTestId("mission-objective").fill(objective);
    await page.getByTestId("mission-plan").click();
  }
  await page.getByTestId("mission-planning").waitFor({ timeout: 60000 });
  check(true, `${label}: the workspace follows the planning job`);
  const plan = await followPlanning(page, label);
  const tPlan = Date.now() - t0;
  console.log(`${stamp()} planning ended: ${plan.status} after ${(tPlan / 1000).toFixed(0)} s`);
  await shot(page, `${label}-1b-planned`);
  const jobs = await page.getByTestId("model-calls").first().textContent().catch(() => "");
  check(/agent:planning/.test(jobs ?? ""), `${label}: the planning trace lists the Planning agent's model calls`);
  if (!["planned", "started"].includes(plan.status)) {
    const why = await page.getByTestId("planning-error").textContent().catch(() => "");
    check(false, `${label}: the model produced a valid plan (status ${plan.status}: ${why})`);
    return { label, plan, tPlan };
  }
  check(true, `${label}: the model's plan passed validation (${plan.approvals} model calls approved)`);
  // a plan from the workspace is a draft: start it; one from the conversation starts by itself
  const start = page.locator(".vx-ms-verify button.vx-ms-primary", { hasText: /Start mission|بدء المهمة/ });
  if (await start.count()) await start.first().click();
  const run = await followMission(page, label);
  const tAll = Date.now() - t0;
  await shot(page, `${label}-3-finished`);
  const mid = await page.evaluate(() => document.querySelector('[data-testid="mission-graph"]') && true);
  check(mid, `${label}: the mission's steps are shown`);
  check(["completed", "completed with issues"].includes(run.status), `${label}: the mission ran to the end (${run.status})`);
  const outcome = page.getByTestId("mission-outcome");
  const grounded = (await outcome.getAttribute("data-grounded").catch(() => null)) === "true";
  check(await outcome.count(), `${label}: the Coordinator's outcome is shown (grounded: ${grounded})`);
  return { label, plan, run, grounded, tPlan, tAll };
}

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({
    viewport: { width: 1600, height: 900 },
    deviceScaleFactor: 1,
    ...(video && out ? { recordVideo: { dir: path.join(out, "video"), size: { width: 1600, height: 900 } } } : {}),
  });
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => m.type() === "error" && !/status of (409|422)/.test(m.text()) && errors.push(m.text()));
  await page.goto(url);
  await openDashboard(page);
  const planner = await api(page, "/api/v1/missions/planner");
  check(planner.body.model_available === true, "a real model is configured for planning");

  const runs = [await runOne(page, OBJECTIVE, "m1", true)];
  if (second) runs.push(await runOne(page, second, "m2", false));

  // the missions as the backend recorded them: model usage, validation, memory
  const list = await api(page, "/api/v1/missions");
  const docs = [];
  for (const it of list.body.items.slice(0, runs.length)) docs.push((await api(page, `/api/v1/missions/${it.id}`)).body);
  for (const m of docs) {
    const p = m.planning || {};
    console.log(JSON.stringify({
      id: m.id, title: m.title, status: m.status, origin: m.origin,
      steps: m.steps.map((s) => `${s.id}:${s.owner}:${s.tool_id}:${s.status}`),
      cross: m.cross_check_results.map((c) => `${c.id}:${c.status}:${c.observed}~${c.expected}`),
      calls: (p.calls || []).map((c) => `${c.stage}:${Math.round(c.latency_ms / 1000)}s:${c.input_tokens}->${c.output_tokens}`),
      rejected: (p.rejected_attempts || []).length, notes: p.notes,
      memory_used: (m.memory_used || []).map((x) => x.id),
      outcome: { grounded: m.outcome?.grounded, bad: m.outcome?.ungrounded_numbers, memory: m.outcome?.memory, text: m.outcome?.text },
    }));
  }
  if (docs.length) check(docs.every((m) => m.origin === "dynamic"), "every mission here was planned dynamically");
  if (second && docs.length > 1) {
    const later = docs[0];
    check((later.memory_used || []).length > 0, "the second mission was offered the first mission's record from memory");
  }
  const audit = await api(page, "/api/v1/guardian/audit?limit=400");
  const acts = (audit.body.items || audit.body || []).map((e) => e.action);
  check(acts.includes("mission.plan"), "Guardian's audit records the planning");
  check(acts.some((a) => /approval.consume:model:/.test(a)), "each approved model call consumed its single-use approval");
  check(errors.length === 0, `no page errors (${errors.join(" | ").slice(0, 300)})`);
  if (out) fs.writeFileSync(path.join(out, "dynamic_e2e.json"), JSON.stringify({ results, runs, docs }, null, 2));
  await ctx.close();
  await browser.close();
  console.log(`${results.length - failures}/${results.length} checks passed`);
  process.exit(failures ? 1 : 0);
})();
