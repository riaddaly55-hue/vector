#!/usr/bin/env node
// End-to-end smoke test of a running V.E.C.T.O.R. instance in a real browser.
// Usage: VECTOR_TOKEN=... node scripts/smoke_hud.mjs [baseUrl] [screenshot.png]
// Requires Playwright with Chromium (`npm i -g playwright` or the cloud image's copy).
import { createRequire } from "node:module";
const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const base = process.argv[2] ?? "http://localhost:8765";
const shot = process.argv[3];
const token = process.env.VECTOR_TOKEN;
if (!token) { console.error("VECTOR_TOKEN is required"); process.exit(2); }

const results = [];
const check = (name, ok, detail = "") => { results.push({ name, ok, detail }); };

const browser = await chromium.launch();
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: shot ? 2 : 1 });
  const errors = [];
  const frames = [];
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("websocket", (ws) => ws.on("framereceived", (f) => { try { frames.push(JSON.parse(f.payload).topic); } catch {} }));

  await page.goto(`${base}/#token=${token}`);
  await page.waitForSelector("text=Intact", { timeout: 15000 });
  await page.waitForTimeout(1500);
  check("token scrubbed from address bar", !page.url().includes("token="));
  check("status operational", (await page.textContent("[data-testid=status]"))?.includes("Operational") ?? false);
  check("system panel shows live profile", (await page.locator("[data-testid=system-panel]").textContent())?.includes("v0.1.0") ?? false);
  check("capabilities listed", (await page.locator("[data-testid=capabilities-panel] li").count()) > 10);
  check("websocket delivered core.state", frames.includes("core.state"), JSON.stringify(frames));
  check("core state rendered", await page.isVisible("text=Core state: idle"));
  check("no browser console errors", errors.length === 0, JSON.stringify(errors));
  if (shot) await page.screenshot({ path: shot });
  await page.click("text=العربية");
  check("RTL switch", (await page.evaluate(() => document.documentElement.dir)) === "rtl");

  // Without a token the app must not reach private data.
  const anon = await browser.newPage();
  const res = await anon.request.get(`${base}/api/v1/system/status`);
  check("private API rejects anonymous", res.status() === 401, String(res.status()));
} finally {
  await browser.close();
}
for (const r of results) console.log(`${r.ok ? "PASS" : "FAIL"}  ${r.name}${r.ok || !r.detail ? "" : `  (${r.detail})`}`);
const failed = results.filter((r) => !r.ok).length;
console.log(failed ? `\n${failed} check(s) failed` : "\nALL CHECKS PASSED");
process.exit(failed ? 1 : 0);
