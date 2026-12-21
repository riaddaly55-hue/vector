// Live restart durability check (Directive #2): a chat plan paused for approval survives a server
// restart and the owner continues it from the HUD. Two phases, with a restart in between that
// keeps the data directory:
//
//   node ../scripts/e2e/restart_check.cjs pause  <server-url> <token-file> <out-dir>
//   (restart the server, keeping its data)
//   node ../scripts/e2e/restart_check.cjs resume <server-url> <token-file> <out-dir>
//
// pause:  sends the thermostat plan from the command bar, waits for the card to stop at the
//         thermostat step ("needs your approval"), and stores the run id and the execution ids
//         of the steps that finished before the pause.
// resume: opens the Missions workspace -> Plans from chat, opens that run (still waiting after the
//         restart), clicks Approve & continue in its card, and checks that the run completed,
//         was verified, and did not run again the steps that finished before the pause.
// No mocks: the real server, Guardian approval, simulated home device and planning model.
const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const [phase, server, tokenFile, outDir] = process.argv.slice(2);
const token = fs.readFileSync(tokenFile, "utf8").trim();
fs.mkdirSync(outDir, { recursive: true });
const state = path.join(outDir, "restart-state.json");
const MISSION = "Simplify 20 + 1, then set the living room thermostat to 21 and then check its status";
let failed = false;
const check = (ok, name, extra = "") => {
  if (!ok) failed = true;
  console.log(`${ok ? "PASS" : "FAIL"} ${name}${extra ? " — " + extra : ""}`);
};

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1600, height: 900 } });
  const api = (p, method = "GET") =>
    page.evaluate(async ([tok, p, m]) => (await fetch(`/api/v1${p}`, { method: m, headers: { Authorization: `Bearer ${tok}` } })).json(), [token, p, method]);
  await page.goto(`${server}/#token=${token}`);
  const open = page.getByRole("button", { name: /Open workspaces|فتح مساحات العمل/ });
  await open.waitFor({ timeout: 20000 });
  await open.click();
  const bar = page.getByRole("textbox", { name: "Ask V.E.C.T.O.R...." });
  await bar.waitFor();
  await page.waitForFunction(() => !document.querySelector(".vx-command input").disabled, null, { timeout: 20000 });

  if (phase === "pause") {
    await bar.fill(MISSION);
    await bar.press("Enter");
    const card = page.locator('[data-testid="plan-card"][data-status="awaiting_approval"]').last();
    await card.waitFor({ timeout: 400000 });
    const runs = (await api("/core/plans?limit=5")).items || [];
    const run = runs.find((x) => x.status === "awaiting_approval");
    await page.screenshot({ path: path.join(outDir, "restart-1-paused.png") });
    check(Boolean(run), "a chat plan paused for approval at the device step", run ? `run=${run.id}` : "no paused run");
    if (run) {
      const before = Object.fromEntries((run.report.steps || []).map((x) => [x.id, x.execution_id]));
      fs.writeFileSync(state, JSON.stringify({ run: run.id, before }, null, 2));
    }
  } else if (phase === "resume") {
    const { run: id, before } = JSON.parse(fs.readFileSync(state, "utf8"));
    const run0 = await api(`/core/plans/${id}`);
    check(run0.status === "awaiting_approval", "after the restart the plan is still waiting for the owner", `status=${run0.status}`);
    await bar.fill("Vector, open missions");
    await bar.press("Enter");
    await page.getByTestId("missions").waitFor({ timeout: 20000 });
    const row = page.getByTestId("plan-run").filter({ hasText: "thermostat" }).first();
    await row.waitFor({ timeout: 20000 });
    await row.locator("button").first().click();
    const card = row.locator('[data-testid="plan-card"]');
    await card.waitFor({ timeout: 10000 });
    check((await card.getAttribute("data-status")) === "awaiting_approval", "the HUD shows the paused run with its card after the restart");
    await page.screenshot({ path: path.join(outDir, "restart-2-after-restart.png") });
    await card.getByTestId("plan-approve").click();
    let run1 = run0;
    for (let i = 0; i < 120 && !["completed", "failed", "refused"].includes(run1.status); i++) {
      await page.waitForTimeout(1000);
      run1 = await api(`/core/plans/${id}`);
    }
    await page.waitForTimeout(1500);
    await page.screenshot({ path: path.join(outDir, "restart-3-resumed.png") });
    const after = Object.fromEntries((run1.report.steps || []).map((x) => [x.id, x.execution_id]));
    const kept = Object.entries(before).filter(([, e]) => e).every(([k, e]) => after[k] === e);
    const steps = (run1.report.steps || []).map((x) => `${x.id}:${x.status}`);
    check(run1.status === "completed" && run1.report.verified === true, "Approve & continue after the restart completes the plan, verified", `status=${run1.status} verified=${run1.report.verified} steps=${steps.join(",")}`);
    check(kept, "steps that finished before the pause were not run again", `before=${JSON.stringify(before)} after=${JSON.stringify(after)}`);
  } else {
    console.error("phase must be pause or resume");
    process.exit(2);
  }
  await browser.close();
  console.log(failed ? "RESTART CHECK: FAIL" : "RESTART CHECK: PASS");
  process.exit(failed ? 1 : 0);
})().catch((e) => {
  console.error(e);
  process.exit(2);
});
