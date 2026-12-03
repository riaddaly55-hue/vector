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

// Real HUD entry points of the 13 design-sheet screens (same map as scripts/visual_qa/canonical.cjs).
const SCREEN_ENTRY = {
  core: [".vx-core-open"],
  research: [".vx-rail-item:nth-child(2)"],
  agents: [".vx-top-icons button:nth-child(1)"],
  device: [".vx-rail-item:nth-child(4)"],
  planner: [".vx-rail-item:nth-child(5)"],
  memory: [".vx-rail-item:nth-child(6)"],
  models: [".vx-rail-item:nth-child(7)"],
  explain3d: [".vx-top-icons button:nth-child(2)"],
  proactive: [".vx-top-icons button:nth-child(3)"],
  settings: [".vx-top-icons button:nth-child(4)"],
  performance: ["[data-testid=activity-panel] .vx-more"],
  perception: [".vx-top-icons button:nth-child(1)", ".vx-tile[data-cap='tools.vision']"],
  platforms: [".vx-top-icons button:nth-child(4)", ".vx-win[data-screen=settings] .vx-win-tab:nth-child(6)"],
};

const results = [];
const check = (name, ok, detail = "") => { results.push({ name, ok, detail }); };

// SwiftShader gives headless Chromium a software WebGL implementation for the Energy Core.
const browser = await chromium.launch({ args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"] });
try {
  const page = await browser.newPage({ viewport: { width: 1600, height: 900 }, deviceScaleFactor: shot ? 2 : 1 });
  const errors = [];
  const frames = [];
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("websocket", (ws) => ws.on("framereceived", (f) => { try { frames.push(JSON.parse(f.payload).topic); } catch {} }));

  await page.goto(`${base}/#token=${token}`);
  await page.waitForSelector("[data-testid=status] >> text=Operational", { timeout: 15000 });
  await page.waitForSelector("[data-renderer=webgl], [data-renderer=fallback]", { timeout: 15000 });
  await page.waitForTimeout(2500);
  check("token scrubbed from address bar", !page.url().includes("token="));
  check("status operational", (await page.textContent("[data-testid=status]"))?.includes("Operational") ?? false);
  check("live CPU metric", /\d+%/.test((await page.textContent("[data-testid='metric-system.cpu']")) ?? ""));
  check("activity chart has samples", (await page.locator(".vx-activity-bar[data-empty=false]").count()) > 0);
  check("energy core uses WebGL", (await page.getAttribute("[data-renderer]", "data-renderer")) === "webgl");
  check("core state rendered", await page.isVisible("[aria-label='Core state: idle']"));
  check("intelligence shows core state", (await page.textContent("[data-testid=core-state-label]")) === "Ready and waiting");
  check("modules show real maturity", ((await page.textContent("[data-testid=modules-panel]")) ?? "").includes("Planned"));
  check("knowledge graph rendered", (await page.locator("[data-testid=knowledge-panel] circle").count()) > 10);
  check("icons rendered", (await page.locator(".vx-rail svg path").count()) > 6);
  check("unbuilt command bar is disabled", await page.isDisabled(".vx-command input"));
  await page.click("[aria-label='System details']");
  check("system details drawer shows profile", ((await page.textContent("[role=dialog]")) ?? "").includes("v0.1.0"));
  await page.keyboard.press("Escape");
  await page.click("[aria-label='All capabilities']");
  check("capabilities listed", (await page.locator("[role=dialog] li").count()) > 10);
  await page.keyboard.press("Escape");
  await page.click("[aria-label='Guardian']");
  check("guardian audit chain intact", ((await page.textContent("[role=dialog]")) ?? "").includes("Intact"));
  await page.keyboard.press("Escape");
  // Every design-sheet screen opens from its real HUD entry point and closes again. Timeouts are
  // generous: with software WebGL (SwiftShader) a frame takes ~250 ms, so Playwright's actionability
  // checks alone take seconds per click.
  for (const [id, steps] of Object.entries(SCREEN_ENTRY)) {
    let ok = false;
    try {
      for (const sel of steps) await page.click(sel, { timeout: 30000 });
      await page.waitForSelector(`.vx-win[data-screen=${id}]`, { timeout: 30000 });
      await page.click(".vx-win-close", { timeout: 30000 });
      await page.waitForSelector(".vx-win", { state: "detached", timeout: 30000 });
      ok = true;
    } catch (e) {
      check(`screen ${id} opens and closes`, false, String(e).split("\n")[0]);
      await page.keyboard.press("Escape");
      continue;
    }
    check(`screen ${id} opens and closes`, ok);
  }
  check("websocket delivered core.state", frames.includes("core.state"), JSON.stringify(frames));
  check("no browser console errors", errors.length === 0, JSON.stringify(errors));
  if (shot) await page.screenshot({ path: shot });
  await page.click("[aria-label='Settings']");
  await page.click(".vx-win[data-screen=settings] .vx-win-tab:nth-child(1)"); // General
  await page.click("text=العربية");
  check("RTL switch", (await page.evaluate(() => document.documentElement.dir)) === "rtl");
  await page.click(".vx-win-close");
  const sys = await page.locator("[data-testid=system-panel]").boundingBox();
  check("RTL mirrors the panels (System panel on the right)", (sys?.x ?? 0) > 800, JSON.stringify(sys));

  // Without a token the app must not reach private data.
  const anon = await browser.newPage();
  const res = await anon.request.get(`${base}/api/v1/system/status`);
  check("private API rejects anonymous", res.status() === 401, String(res.status()));
} catch (e) {
  check("smoke run completed", false, String(e).split("\n")[0]);
} finally {
  await browser.close();
}
for (const r of results) console.log(`${r.ok ? "PASS" : "FAIL"}  ${r.name}${r.ok || !r.detail ? "" : `  (${r.detail})`}`);
const failed = results.filter((r) => !r.ok).length;
console.log(failed ? `\n${failed} check(s) failed` : "\nALL CHECKS PASSED");
process.exit(failed ? 1 : 0);
