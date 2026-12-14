// Browser end-to-end run of the Mission Engine v0 against a REAL gateway
// (scripts/e2e/chat_stack.py --mode mock [--scholarly openalex]).
//
//   node scripts/e2e/missions_e2e.cjs <url-file> [out-dir] [--video]
//
// Everything that runs a step is real: the Mission Engine, the tool service, Guardian, the Reality Engine,
// the scientific engine, the agents' privilege lists and SQLite persistence. The chat model is the e2e mock
// provider, and the mission path does not use it (templates are deterministic). The research step calls the
// live OpenAlex API only if the gateway was started with --scholarly openalex AND the user approves it here.
const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const args = process.argv.slice(2);
const [urlFile, out] = args.filter((a) => !a.startsWith("--"));
const video = args.includes("--video");
const url = fs.readFileSync(urlFile, "utf8").trim();
const token = new URL(url).hash.replace("#token=", "");
if (out) fs.mkdirSync(out, { recursive: true });

let failures = 0;
const results = [];
const check = (ok, what) => {
  console.log(`${ok ? "PASS" : "FAIL"} ${what}`);
  results.push({ ok: !!ok, what });
  if (!ok) failures++;
};
const metrics = {};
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
const pause = (page, ms) => (video ? page.waitForTimeout(ms) : Promise.resolve());

async function openDashboard(page) {
  const open = page.getByRole("button", { name: /Open workspaces|فتح مساحات العمل/ });
  if (await open.count()) await open.first().click();
  await page.waitForFunction(() => document.querySelector(".vx-command input") && !document.querySelector(".vx-command input").disabled, null, { timeout: 20000 });
}
async function command(page, text) {
  const bar = page.locator(".vx-command input");
  await bar.fill(text);
  await bar.press("Enter");
}
const status = (page) => page.getByTestId("mission-status").textContent();
const waitStatus = (page, re, timeout = 30000) =>
  page.waitForFunction((src) => new RegExp(src).test(document.querySelector('[data-testid="mission-status"]')?.textContent ?? ""), re.source, { timeout });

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
  // the deliberate needs-input request (part C) answers 422; the browser logs that as a resource error
  page.on("console", (m) => m.type() === "error" && !/status of 422/.test(m.text()) && errors.push(m.text()));
  await page.goto(url);
  await openDashboard(page);
  // pass --scholarly when the gateway was started with --scholarly openalex (live network after approval)
  const scholarly = args.includes("--scholarly");

  // ---- A: a mission started from the workspace -------------------------------------------
  await command(page, "Vector, open missions");
  await page.getByTestId("missions").waitFor({ timeout: 15000 });
  check(true, "the missions workspace opens by name from the command bar");
  await pause(page, 800);
  const objective = "Create two meshing spur gears with 20 and 50 teeth, module 2 mm, driver speed 1500 rpm";
  await page.getByTestId("mission-objective").fill(objective);
  await pause(page, 600);
  await shot(page, "01-objective");
  const t0 = Date.now();
  await page.getByTestId("mission-start").click();
  await waitStatus(page, /awaiting approval|completed|failed/);
  metrics.to_first_settle_ms = Date.now() - t0;
  const firstStatus = await status(page);
  const missionId = (await api(page, "/api/v1/missions?limit=1")).body.items[0].id;
  let m = (await api(page, `/api/v1/missions/${missionId}`)).body;
  const by = Object.fromEntries(m.steps.map((s) => [s.id, s]));
  check(m.template === "gear_train_investigation" && m.steps.length === 4, `compiled the gear template into 4 bound steps (${m.steps.map((s) => s.id).join(",")})`);
  check(by.S1.status === "completed" && by.S1.owner === "user" && by.S1.artifacts.scene_id, `S1 reality.create ran with the user's own values → scene ${by.S1.artifacts.scene_id}`);
  check(by.S2.status === "completed" && by.S2.owner === "engineering", `S2 reality.simulate ran as agent:engineering (${by.S2.summary})`);
  check(by.S3.status === "completed" && by.S3.owner === "mathematics", `S3 science.evaluate_model ran as agent:mathematics (${by.S3.summary})`);
  check(by.S4.status === "awaiting_approval" && by.S4.decision.verdict, `S4 web.search_scholarly (R2 network) paused for Guardian approval [${by.S4.decision.verdict}/${by.S4.decision.rule}]`);
  check(/awaiting approval/.test(firstStatus), "the workspace shows the mission awaiting approval");
  const xs = Object.fromEntries(m.cross_check_results.map((c) => [c.id, c]));
  check(true, `cross-checks so far: ${m.cross_check_results.map((c) => `${c.id}=${c.status}`).join(", ") || "none yet"}`);
  const approvals = (await api(page, "/api/v1/guardian/approvals")).body;
  check(JSON.stringify(approvals).includes(by.S4.approval_id), "the same approval is listed by Guardian (/guardian/approvals)");
  await page.getByTestId("mission-approval").waitFor();
  await pause(page, 1200);
  await shot(page, "02-awaiting-approval");

  // approve the network step in the UI
  const t1 = Date.now();
  await page.getByTestId("approve-S4").click();
  await waitStatus(page, /^(completed|completed with issues|failed)$/, 60000);
  metrics.approval_to_finish_ms = Date.now() - t1;
  m = (await api(page, `/api/v1/missions/${missionId}`)).body;
  const s4 = m.steps.find((s) => s.id === "S4");
  const speed = m.cross_check_results.find((c) => c.id === "output_speed");
  const centre = m.cross_check_results.find((c) => c.id.startsWith("centre"));
  check(speed && speed.status === "passed", `cross-check solver vs mathematics: output speed ${speed?.observed} vs ${speed?.expected} rpm`);
  check(centre && centre.status === "passed", `cross-check scene vs mathematics: centre distance ${centre?.observed} vs ${centre?.expected} mm`);
  if (scholarly) check(s4.status === "completed" && s4.summary, `S4 after approval ran live against OpenAlex as agent:research: ${s4.summary}`);
  else check(s4.status !== "completed", `S4 after approval honestly not completed without a scholarly provider: ${s4.status} (${s4.error?.code ?? ""})`);
  check(["completed", "completed_with_issues"].includes(m.status), `mission finished: ${m.status}; objective achieved = ${m.verification.objective_achieved}`);
  metrics.mission = { id: missionId, status: m.status, digest: m.digest, steps: m.steps.map((s) => ({ id: s.id, owner: s.owner, tool: s.tool_id, status: s.status, ms: s.duration_ms, summary: s.summary })) };
  await page.getByTestId("mission-verification").scrollIntoViewIfNeeded();
  await pause(page, 1000);
  await shot(page, "03-completed");
  await page.getByTestId("mission-report").locator("summary").click();
  await pause(page, 1500);
  await shot(page, "04-report");
  const report = (await api(page, `/api/v1/missions/${missionId}/report`)).body;
  check(typeof report === "string" && report.includes(objective) && report.includes("No language model"), "the report quotes the objective verbatim and states no language model contributed");
  if (out) fs.writeFileSync(path.join(out, "mission-report.md"), String(report));
  const events = (await api(page, `/api/v1/missions/${missionId}/events`)).body;
  const kinds = (events.items ?? []).map((e) => e.kind);
  check(kinds.includes("created") && kinds.includes("finished"), `persisted event log: ${kinds.join(" → ")}`);
  const audit = (await api(page, "/api/v1/guardian/audit?limit=200")).body;
  const auditText = JSON.stringify(audit);
  check(["mission.create", "mission.approvals"].every((a) => auditText.includes(a)), "audit log records mission.create and mission.approvals");

  // open the scene the mission built in the modelling workspace
  await page.getByTestId("mission-open-scene").click();
  await page.locator(".vx-model").waitFor({ timeout: 20000 });
  await page.waitForTimeout(2500);
  check(true, "the mission's scene opens in the modelling workspace");
  await shot(page, "05-scene");
  await page.keyboard.press("Escape");
  await page.waitForTimeout(400);

  // ---- B: a mission launched from the conversation (Core → Mission Engine) ----------------
  await command(page, "Vector, run a mission to create two gears with 24 and 36 teeth, module 1.5 mm, driver speed 600 rpm");
  await page.getByTestId("missions").waitFor({ timeout: 20000 });
  await waitStatus(page, /awaiting approval|completed|failed/);
  const m2 = (await api(page, "/api/v1/missions?limit=1")).body.items[0];
  check(m2.id !== missionId, `the Core launched a second mission from the conversation (${m2.status}) and the workspace opened on it`);
  await pause(page, 800);
  await shot(page, "06-core-launched");
  await page.getByTestId("deny-S4").click();
  await waitStatus(page, /^(completed|completed with issues|failed)$/);
  const d2 = (await api(page, `/api/v1/missions/${m2.id}`)).body;
  const s4b = d2.steps.find((s) => s.id === "S4");
  check(s4b.status === "refused" && d2.status === "completed_with_issues", `denying the network step: S4 ${s4b.status}, mission ${d2.status} (not reported as achieved)`);
  const x2 = d2.cross_check_results.find((c) => c.id === "output_speed");
  check(x2 && x2.status === "passed", `second mission output speed ${x2?.observed} vs ${x2?.expected} rpm`);
  await pause(page, 1200);
  await shot(page, "07-denied");

  // ---- C: a missing value is asked for, never invented --------------------------------------
  await page.getByTestId("mission-objective").fill("Create two meshing gears with 20 and 50 teeth, module 2 mm");
  await page.getByTestId("mission-start").click();
  const alert = page.locator(".vx-ms-error");
  await alert.waitFor({ timeout: 10000 });
  const alertText = await alert.textContent();
  check(/speed/i.test(alertText) && /driver_speed_rpm/.test(alertText), `no driver speed → asked, nothing invented: "${alertText}"`);
  check((await api(page, "/api/v1/missions?limit=5")).body.items.length === 2, "no mission was created for the incomplete objective");
  await pause(page, 1200);
  await shot(page, "08-needs-input");

  check(errors.length === 0, `no page errors (${errors.length})${errors.length ? ": " + errors.slice(0, 3).join(" | ") : ""}`);
  await ctx.close();
  await browser.close();
  if (out) fs.writeFileSync(path.join(out, "missions-e2e.json"), JSON.stringify({ results, metrics, scholarly }, null, 2));
  console.log(JSON.stringify(metrics, null, 2));
  console.log(`${results.length - failures}/${results.length} passed`);
  process.exit(failures ? 1 : 0);
})().catch((e) => {
  console.error(e);
  process.exit(2);
});
