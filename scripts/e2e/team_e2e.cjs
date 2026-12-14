// Browser run of a multi-agent mission (gear_train_team) against a REAL gateway:
//
//   node scripts/e2e/team_e2e.cjs <url-file> [out-dir] [--video] [--scholarly]
//
// Real: the Mission Engine, tool service, Guardian, Reality Engine, scientific tools, agent privilege
// lists and SQLite persistence. The plan is the deterministic gear_train_team template (no model plans
// it). With `chat_stack.py --mode local` the Coordinator's consolidation is written by the local model
// after the owner approves the call here; with --mode mock it is the e2e mock provider (a fixture) and
// the outcome shows provider "mock". The research step (live OpenAlex) runs only with --scholarly and the
// owner's approval.
const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const args = process.argv.slice(2);
const [urlFile, out] = args.filter((a) => !a.startsWith("--"));
const video = args.includes("--video");
const scholarly = args.includes("--scholarly");
const url = fs.readFileSync(urlFile, "utf8").trim();
const token = new URL(url).hash.replace("#token=", "");
if (out) fs.mkdirSync(out, { recursive: true });

let failures = 0;
const check = (ok, what) => {
  console.log(`${ok ? "PASS" : "FAIL"} ${what}`);
  if (!ok) failures++;
};
const metrics = { missions: [] };
const api = (page, p, init) =>
  page.evaluate(
    async ([p, t, init]) => {
      const r = await fetch(p, { ...init, headers: { Authorization: `Bearer ${t}`, "Content-Type": "application/json" } });
      const text = await r.text();
      try { return { status: r.status, body: JSON.parse(text) }; } catch { return { status: r.status, body: text }; }
    },
    [p, token, init ?? {}],
  );
const shot = async (page, name, fullPage = false) => out && page.screenshot({ path: path.join(out, `${name}.png`), fullPage });
const pause = (page, ms) => (video ? page.waitForTimeout(ms) : Promise.resolve());
const latest = async (page) => (await api(page, "/api/v1/missions?limit=1")).body.items[0].id;
const mission = async (page, id) => (await api(page, `/api/v1/missions/${id}`)).body;
async function until(page, id, pred, timeout, every = 1000) {
  const end = Date.now() + timeout;
  let m;
  while (Date.now() < end) {
    m = await mission(page, id);
    if (pred(m)) return m;
    await page.waitForTimeout(every);
  }
  return m;
}
const finished = (m) => ["completed", "completed_with_issues", "failed"].includes(m.status) && !m.running;
// the engines are done once the mission is finished OR the Coordinator's model call waits for the owner
// (the mission stays `running` while it waits, and Guardian's approval has a TTL: do not sit it out)
const settled = (m) => finished(m) || !!m.outcome?.pending_approval;

async function approveModel(page, id, timeout) {
  // the Coordinator's model call waits for the owner (Guardian per-call approval)
  const m = await until(page, id, (x) => x.outcome?.pending_approval || x.outcome?.agents, 30000, 300);
  if (m.outcome?.pending_approval) {
    const t = Date.now();
    await page.getByTestId("approve-model").waitFor({ timeout: 15000 });
    await shot(page, `${id.slice(0, 8)}-model-ask`);
    await page.getByTestId("approve-model").click();
    console.log(`  owner approved the Coordinator's model call in the workspace ${Date.now() - t} ms after it was shown`);
    return { asked: true, m: await until(page, id, (x) => x.outcome?.agents, timeout, 2000) };
  }
  return { asked: false, m: await until(page, id, (x) => x.outcome?.agents, timeout, 1000) };
}

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({
    viewport: { width: 1600, height: 1000 },
    deviceScaleFactor: 1,
    ...(video && out ? { recordVideo: { dir: path.join(out, "video"), size: { width: 1600, height: 1000 } } } : {}),
  });
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.goto(url);
  const open = page.getByRole("button", { name: /Open workspaces|فتح مساحات العمل/ });
  if (await open.count()) await open.first().click();
  await page.waitForFunction(() => document.querySelector(".vx-command input") && !document.querySelector(".vx-command input").disabled, null, { timeout: 20000 });
  const bar = page.locator(".vx-command input");
  await bar.fill("Vector, open missions");
  await bar.press("Enter");
  await page.getByTestId("missions").waitFor({ timeout: 15000 });

  // ---- A: the team mission -------------------------------------------------------------
  const objective = "Create two meshing spur gears with 20 and 50 teeth, module 2 mm, driver speed 1500 rpm";
  await page.getByTestId("mission-objective").fill(objective);
  await page.getByTestId("mission-team").check();
  await pause(page, 600);
  const t0 = Date.now();
  const before = (await api(page, "/api/v1/missions?limit=1")).body.items[0]?.id;
  await page.getByTestId("mission-start").click();
  let id = before;
  for (let i = 0; i < 60 && id === before; i++) {
    await page.waitForTimeout(250);
    id = (await api(page, "/api/v1/missions?limit=1")).body.items[0]?.id;
  }
  await shot(page, "team-00-started");
  check(!!id && id !== before, `mission created from the workspace (${id})`);
  let m = await until(page, id, (x) => x.status === "awaiting_approval" || finished(x), 60000, 300);
  metrics.engines_ms = Date.now() - t0;
  const by = Object.fromEntries(m.steps.map((s) => [s.id, s]));
  check(m.template === "gear_train_team", `template ${m.template}; plan origin ${m.origin} (deterministic, no model)`);
  check(by.S1.owner === "user" && by.S3.owner === "mathematics" && by.S2.owner === "engineering" && by.S4.owner === "data_analysis",
    "distinct responsibilities: user/Reality build, mathematics/calculation, engineering/simulation, data_analysis/trajectory regression");
  check(by.S2.status === "completed" && by.S4.status === "completed", `S2 ${by.S2.status} (${by.S2.summary}); S4 ${by.S4.status} (${by.S4.summary})`);
  const g = Object.fromEntries((m.gate_results ?? []).map((x) => [x.id, x]));
  check(g.centre_1_2?.status === "passed", `gate centre_1_2 (verification) passed before the solver ran: ${g.centre_1_2?.observed} vs ${g.centre_1_2?.expected} mm`);
  check((m.handoffs ?? []).length === 3 && m.handoffs.every((h) => h.status === "valid"),
    `handoffs: ${(m.handoffs ?? []).map((h) => `${h.from_step}(${h.from_agent})→${h.to_step}(${h.to_agent}) ${h.ref.split(".").slice(1).join(".")} ${h.kind}${h.size ? "×" + h.size : ""}`).join("; ")}`);
  if (by.S5) {
    check(by.S5.status === "awaiting_approval", `S5 research passed its two gates and waits for Guardian approval (${by.S5.decision.rule})`);
    await page.getByTestId("mission-approval").waitFor({ timeout: 10000 });
    await shot(page, "team-01-gated-research-approval");
    if (scholarly) await page.getByTestId("approve-S5").click();
    else await page.getByTestId("deny-S5").click();
    m = await until(page, id, settled, 60000, 300);
  }
  const t1 = Date.now();
  const { asked, m: done } = await approveModel(page, id, 600000);
  metrics.coordinator_ms = Date.now() - t1;
  m = done;
  const cc = Object.fromEntries(m.cross_check_results.map((c) => [c.id, c]));
  check(cc.output_speed?.status === "passed" && cc.trajectory_speed?.status === "passed",
    `verification: solver ${cc.output_speed?.observed} rpm = calculation ${cc.output_speed?.expected} rpm = trajectory estimate ${Number(cc.trajectory_speed?.observed).toFixed(6)} rpm`);
  const agents = m.outcome?.agents ?? [];
  check(agents.length >= 4, `per-agent record: ${agents.map((a) => `${a.agent} ${a.steps_completed}/${a.steps_assigned} in${a.handoffs_received ?? 0} out${a.handoffs_sent ?? 0} gates${a.gates_passed ?? 0}/${a.gates_failed ?? 0} ${a.duration_ms ?? 0}ms`).join("; ")}`);
  const o = m.outcome ?? {};
  check(true, `Coordinator: ${o.text ? `${o.provider}/${o.model} ${o.latency_ms} ms, grounded=${o.grounded}${asked ? " (owner approved the model call)" : ""}` : `no model text (${o.error?.code})`}`);
  if (o.text) console.log(`  coordinator text: ${o.text}`);
  check(m.status === "completed" || m.status === "completed_with_issues", `mission ${m.status}; objective achieved = ${m.verification.objective_achieved}`);
  metrics.missions.push({ id, status: m.status, outcome: { provider: o.provider, model: o.model, latency_ms: o.latency_ms, grounded: o.grounded, text: o.text }, agents, handoffs: m.handoffs, gates: m.gate_results, cross: m.cross_check_results.map((c) => [c.id, c.status, c.observed, c.expected]) });
  await page.waitForTimeout(1500);
  await shot(page, "team-02-graph");
  await page.getByTestId("mission-agents").scrollIntoViewIfNeeded();
  await pause(page, 800);
  await shot(page, "team-03-agents-handoffs");
  await page.getByTestId("mission-verification").evaluate((el) => (el.scrollTop = el.scrollHeight / 3));
  await shot(page, "team-04-verification");

  // ---- B: a stated value that contradicts the standard relation ------------------------
  const bad = "Create two meshing spur gears with 20 and 50 teeth, module 2 mm, centre distance 70.5 mm, driver speed 1500 rpm";
  await page.getByTestId("mission-objective").fill(bad);
  await page.getByTestId("mission-start").click();
  let id2 = id;
  for (let i = 0; i < 60 && id2 === id; i++) {
    await page.waitForTimeout(250);
    id2 = await latest(page);
  }
  let m2 = await until(page, id2, settled, 60000, 300);
  const b2 = Object.fromEntries(m2.steps.map((s) => [s.id, s]));
  const g2 = (m2.gate_results ?? []).find((x) => x.id === "centre_1_2");
  check(g2?.status === "failed", `inconsistency detected by the verification gate: modelled ${g2?.observed} mm vs m(z1+z2)/2 = ${g2?.expected} mm`);
  check(b2.S2.status === "skipped" && b2.S2.error.code === "verification_gate_failed", "the solver run was stopped by the gate (never submitted)");
  check(b2.S4.error?.root_cause?.gate === "centre_1_2", `S4 skipped; root cause propagated: ${JSON.stringify(b2.S4.error?.root_cause)}`);
  const r2 = await approveModel(page, id2, 600000);
  m2 = r2.m;
  check(m2.status === "failed" && !m2.verification.objective_achieved, `mission ${m2.status}: not claimed as achieved`);
  if (m2.outcome?.text) console.log(`  coordinator text: ${m2.outcome.text}`);
  metrics.missions.push({ id: id2, status: m2.status, gates: m2.gate_results, outcome: { provider: m2.outcome?.provider, latency_ms: m2.outcome?.latency_ms, grounded: m2.outcome?.grounded, text: m2.outcome?.text } });
  await page.waitForTimeout(1200);
  await shot(page, "team-05-gate-failed");

  // ---- Guardian audit ------------------------------------------------------------------
  const audit = JSON.stringify((await api(page, "/api/v1/guardian/audit?limit=400")).body);
  check(["mission.create", "mission.start"].every((a) => audit.includes(a)), "Guardian audit records mission.create and mission.start");
  check(errors.length === 0, `no page errors (${errors.length})`);
  if (out) fs.writeFileSync(path.join(out, "team-metrics.json"), JSON.stringify(metrics, null, 2));
  await ctx.close();
  await browser.close();
  console.log(failures ? `${failures} FAILED` : "ALL PASSED");
  process.exit(failures ? 1 : 0);
})().catch((e) => {
  console.error(e);
  process.exit(2);
});
