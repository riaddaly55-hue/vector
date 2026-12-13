// Scaling measurement for the modelling workspace against a REAL gateway (scripts/e2e/chat_stack.py):
// gear trains of 2, 4, 8 and 12 gears are created through the REST tool path, then opened in the
// workspace and measured while they turn.
//   node scripts/e2e/reality_scaling.cjs <url-file> [out.json]
// Headless Chromium renders WebGL in software (SwiftShader) on the CPU: these frame rates measure
// that, not a GPU and not the target Chromebook. Backend times include Guardian and SQLite.
const fs = require("fs");
const { chromium } = require("playwright");

const [urlFile, outFile] = process.argv.slice(2);
const url = fs.readFileSync(urlFile, "utf8").trim();
const token = new URL(url).hash.replace("#token=", "");
const TEETH = [24, 36, 18, 30, 20, 40, 22, 34, 26, 32, 19, 28];

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1600, height: 900 }, deviceScaleFactor: 1 });
  await page.goto(url);
  await page.waitForTimeout(2500);
  await page.getByRole("button", { name: "Open workspaces" }).click();
  await page.waitForFunction(() => document.querySelector(".vx-command input") && !document.querySelector(".vx-command input").disabled);
  const rows = [];
  for (const n of [2, 4, 8, 12]) {
    const created = await page.evaluate(
      async ([t, teeth]) => {
        const t0 = performance.now();
        const r = await fetch("/api/v1/reality/scenes", {
          method: "POST",
          headers: { Authorization: `Bearer ${t}`, "Content-Type": "application/json" },
          body: JSON.stringify({ request: { name: `Train of ${teeth.length}`, teeth, module_mm: 2 } }),
        });
        const body = await r.json();
        const ms = performance.now() - t0;
        const t1 = performance.now();
        const g = await fetch(`/api/v1/reality/scenes/${body.output.scene_id}/geometry`, { headers: { Authorization: `Bearer ${t}` } });
        const bytes = (await g.text()).length;
        return { status: body.execution.status, id: body.output.scene_id, createMs: ms, geometryMs: performance.now() - t1, bytes };
      },
      [token, TEETH.slice(0, n)],
    );
    const bar = page.locator(".vx-command input");
    await bar.fill("open modeling");
    await bar.press("Enter");
    const ws = page.getByTestId("modeling-workspace");
    await ws.waitFor();
    const t0 = Date.now();
    await ws.locator(".vx-model-recent button", { hasText: `Train of ${n} ` }).first().click();
    await page.waitForFunction(() => document.querySelector('[data-testid="model-fps"]')?.dataset.fps, null, { timeout: 60000 });
    const openMs = Date.now() - t0;
    await page.waitForTimeout(4000); // let the adaptive resolution settle
    const samples = [];
    for (let i = 0; i < 6; i++) {
      await page.waitForTimeout(1050);
      samples.push(await ws.getByTestId("model-fps").evaluate((el) => ({ ...el.dataset })));
    }
    const fps = samples.reduce((s, r) => s + Number(r.fps), 0) / samples.length;
    const last = samples[samples.length - 1];
    const heapMB = await page.evaluate(() => performance.memory && performance.memory.usedJSHeapSize / 1048576);
    const row = {
      gears: n,
      status: created.status,
      createMs: Math.round(created.createMs),
      geometryFetchMs: Math.round(created.geometryMs),
      geometryKB: Math.round(created.bytes / 1024),
      openToFirstStatsMs: openMs,
      fps: Number(fps.toFixed(2)),
      cpuSubmitMs: Number(last.frameMs),
      pixelRatio: Number(last.ratio),
      triangles: Number(last.triangles),
      heapMB: Number(heapMB.toFixed(1)),
    };
    console.log(JSON.stringify(row));
    rows.push(row);
    await page.keyboard.press("Escape");
    await ws.waitFor({ state: "detached" });
  }
  if (outFile) fs.writeFileSync(outFile, JSON.stringify(rows, null, 2));
  await browser.close();
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
