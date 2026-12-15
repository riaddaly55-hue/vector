// Browser check of the research workspace's Graph tab against a REAL gateway (chat_stack.py) whose
// data directory already holds finished researches (for example a copy of the live OpenAlex run's):
//
//   node scripts/e2e/research_graph_e2e.cjs <url-file> <research-question-prefix> [out-dir]
//
// Real: the stored research records, the knowledge-graph projection (rebuilt through the audited
// API first) and the workspace. Nothing here searches or fetches; no approval is decided.
const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const [urlFile, prefix, out] = process.argv.slice(2);
const url = fs.readFileSync(urlFile, "utf8").trim();
const token = new URL(url).hash.replace("#token=", "");
const base = url.split("#")[0].replace(/\/$/, "");
if (out) fs.mkdirSync(out, { recursive: true });
let failures = 0;
const check = (ok, what) => {
  console.log(`${ok ? "PASS" : "FAIL"} ${what}`);
  if (!ok) failures++;
};
const api = async (method, p) => {
  const r = await fetch(`${base}/api/v1${p}`, { method, headers: { Authorization: `Bearer ${token}` } });
  return { status: r.status, body: await r.json() };
};

(async () => {
  const rebuilt = await api("POST", "/knowledge/rebuild");
  check(rebuilt.status === 200 && rebuilt.body.researches > 0, `graph rebuilt from ${rebuilt.body.researches} stored researches`);
  const browser = await chromium.launch();
  const page = await (await browser.newContext({ viewport: { width: 1600, height: 1000 }, deviceScaleFactor: 1 })).newPage();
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
  await page.getByRole("button", { name: new RegExp(`^${prefix.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}`) }).first().click();
  await page.getByTestId("research-tab-graph").click();
  await page.getByTestId("research-graph").waitFor({ timeout: 15000 });
  const rid = await page.evaluate(async ([b, t, p]) => {
    const r = await fetch(`${b}/api/v1/research?limit=50`, { headers: { Authorization: `Bearer ${t}` } });
    return (await r.json()).items.find((x) => x.question.startsWith(p)).id;
  }, [base, token, prefix]);
  const g = (await api("GET", `/knowledge/research/${rid}?connected=true`)).body;
  const shown = await page.getByTestId("research-graph-node").count();
  const hiddenEvidence = (await page.getByTestId("research-graph-kind-evidence").getAttribute("aria-pressed")) === "false";
  const expected = g.nodes.filter((n) => !(hiddenEvidence && n.kind === "evidence")).length;
  check(shown === expected, `the tab draws every node the API returns (${shown}/${expected})`);
  for (const k of ["research", "source", "work", "concept", "evidence"]) {
    check(g.nodes.some((n) => n.kind === k), `the projection holds ${k} nodes (${g.nodes.filter((n) => n.kind === k).length})`);
  }
  check(g.edges.every((e) => e.origin === rid || g.linked_research.includes(e.origin)) && g.edges.every((e) => e.basis), "every edge names its research and its rule");
  if (out) await page.screenshot({ path: path.join(out, "graph-tab.png"), fullPage: true });
  // a work: its links say why (same work by …)
  await page.locator('[data-testid="research-graph-node"][data-kind="work"] .vx-kg-hit').first().click();
  const links = await page.getByTestId("research-graph-links").innerText();
  check(/copy_of/.test(links) && /same work by/.test(links), "a work node lists its copy_of links with their rule");
  if (out) await page.locator('[data-testid="research-graph-detail"]').screenshot({ path: path.join(out, "graph-work-detail.png") });
  // an evidence item opens in its source with the excerpt marked
  const ev = page.getByTestId("research-graph-kind-evidence");
  if ((await ev.getAttribute("aria-pressed")) === "false") await ev.click();
  await page.locator('[data-testid="research-graph-node"][data-kind="evidence"] .vx-kg-hit').first().click();
  await page.getByTestId("research-graph-open-evidence").click();
  const mark = page.getByTestId("research-excerpt-mark");
  await mark.waitFor({ timeout: 15000 });
  check((await mark.innerText()).length > 20, "evidence opens in its source text with the excerpt marked");
  if (out) await page.screenshot({ path: path.join(out, "graph-evidence-in-source.png") });
  check(errors.length === 0, `no page errors (${errors.join(" | ")})`);
  await browser.close();
  console.log(failures ? `${failures} FAILED` : "ALL PASSED");
  process.exit(failures ? 1 : 0);
})().catch((e) => {
  console.error(e);
  process.exit(2);
});
