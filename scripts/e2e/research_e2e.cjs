// Browser run of the research workspace against a REAL gateway (chat_stack.py, any mode):
//
//   node scripts/e2e/research_e2e.cjs <url-file> [out-dir]
//
// Real: the research engine, durable research.run job, Guardian, tool service and SQLite. With no
// scholarly provider enabled, no network action is proposed and the run reports that honestly.
const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const [urlFile, out] = process.argv.slice(2);
const url = fs.readFileSync(urlFile, "utf8").trim();
const token = new URL(url).hash.replace("#token=", "");
if (out) fs.mkdirSync(out, { recursive: true });
let failures = 0;
const check = (ok, what) => {
  console.log(`${ok ? "PASS" : "FAIL"} ${what}`);
  if (!ok) failures++;
};

(async () => {
  const browser = await chromium.launch();
  const page = await (await browser.newContext({ viewport: { width: 1600, height: 900 }, deviceScaleFactor: 1 })).newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  await page.goto(url);
  const open = page.getByRole("button", { name: /Open workspaces|فتح مساحات العمل/ });
  if (await open.count()) await open.first().click();
  await page.waitForFunction(() => document.querySelector(".vx-command input") && !document.querySelector(".vx-command input").disabled, null, { timeout: 20000 });
  const bar = page.locator(".vx-command input");
  await bar.fill("Vector, open research lab");
  await bar.press("Enter");
  await page.getByTestId("research").waitFor({ timeout: 15000 });
  check(true, "the research workspace opens by name from the command bar");
  const t0 = Date.now();
  await page.getByTestId("research-question").fill("What is the effect of graphene anodes on lithium battery capacity?");
  await page.getByTestId("research-start").click();
  await page.getByTestId("run-status").waitFor({ timeout: 15000 });
  const returned = Date.now() - t0;
  await page.getByTestId("research-report").waitFor({ timeout: 120000 });
  const status = await page.getByTestId("run-status").textContent();
  check(status !== "running", `the background run finished as "${status}" and its report is shown`);
  if (out) await page.screenshot({ path: path.join(out, "research-workspace.png") });
  const view = await page.evaluate(async (t) => {
    const r = await fetch("/api/v1/research?limit=1", { headers: { Authorization: `Bearer ${t}` } });
    const id = (await r.json()).items[0].id;
    return (await fetch(`/api/v1/research/${id}`, { headers: { Authorization: `Bearer ${t}` } })).json();
  }, token);
  const run = view.runs[view.runs.length - 1];
  check(Boolean(run.summary.job_id), `the run is a durable job (${run.summary.job_id})`);
  check(errors.length === 0, `no page errors (${errors.join(" | ")})`);
  console.log(JSON.stringify({ start_to_running_ms: returned, total_ms: Date.now() - t0, run_status: run.status }));
  await browser.close();
  process.exit(failures ? 1 : 0);
})();
