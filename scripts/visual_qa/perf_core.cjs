// Frame cost of the full-stage core scene per quality tier (static lab build or dev server).
//   PERF_URL=http://127.0.0.1:5175/core-perf.html node scripts/visual_qa/perf_core.cjs
const { chromium } = require("playwright");
const URL = process.env.PERF_URL ?? "http://127.0.0.1:5173/core-perf.html";
(async () => {
  const browser = await chromium.launch({ args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"] });
  for (const tier of ["static", "low", "balanced", "ultra"]) {
    const page = await browser.newPage({ viewport: { width: 1600, height: 900 }, deviceScaleFactor: 1 });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.goto(`${URL}?tier=${tier}&seconds=6`);
    await page.waitForFunction(() => document.title === "perf-done", null, { timeout: 60000 });
    const perf = await page.evaluate(() => window.perf);
    console.log(JSON.stringify({ ...perf, errors }));
    await page.close();
  }
  await browser.close();
})();
