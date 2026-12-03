// Fit the silk shading (fresnel gain/power, edge gain, stipple gain) and shell gains (rim, body)
// for a fixed geometry from fit_core.cjs. Adds "shade" and "shell" to the fit JSON in place.
//
//   node scripts/visual_qa/fit_shade.cjs <ref.json> <fit.json> [budget=300]
const { chromium } = require("playwright");
const fs = require("fs");

const [refPath, fitPath, budgetArg = "300"] = process.argv.slice(2);
const fit = JSON.parse(fs.readFileSync(fitPath, "utf8"));
const BOUNDS = [[0.2, 2.5], [1.2, 5], [0, 1.5], [0, 0.8], [0.2, 2], [0, 0.25]];
let seed = 5;
const rand = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
const gauss = () => Math.sqrt(-2 * Math.log(rand() + 1e-12)) * Math.cos(2 * Math.PI * rand());

(async () => {
  const browser = await chromium.launch({ args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"] });
  const page = await browser.newPage({ viewport: { width: 460, height: 460 } });
  await page.goto(process.env.LAB_URL ?? "http://127.0.0.1:5175/core-lab.html");
  await page.waitForFunction(() => document.title === "lab-ready", null, { timeout: 60000 });
  await page.evaluate((r) => window.lab.setReference(r), JSON.parse(fs.readFileSync(refPath, "utf8")));
  const score = async (x) =>
    (await page.evaluate(([v, sh, sl]) => window.lab.evaluate([v], sh, sl), [fit.vector, x.slice(0, 4), x.slice(4)]))[0];
  let cur = fit.shade && fit.shell ? [...fit.shade, ...fit.shell] : [0.9, 2.6, 0.5, 0.22, 1.1, 0.07];
  let best = await score(cur);
  console.log(`start ${best.score.toFixed(3)}`);
  let sigma = 0.2;
  for (let i = 0; i < Number(budgetArg); i++) {
    const cand = cur.map((v, j) => Math.min(BOUNDS[j][1], Math.max(BOUNDS[j][0], v + gauss() * sigma * (BOUNDS[j][1] - BOUNDS[j][0]) * 0.3)));
    const s = await score(cand);
    if (s.score > best.score) { cur = cand; best = s; sigma = Math.min(0.5, sigma * 1.3); } else sigma = Math.max(0.02, sigma * 0.95);
  }
  console.log(`best ${JSON.stringify(best)}`);
  fit.shade = cur.slice(0, 4).map((x) => Number(x.toFixed(3)));
  fit.shell = cur.slice(4).map((x) => Number(x.toFixed(3)));
  fit.score = best;
  fs.writeFileSync(fitPath, JSON.stringify(fit, null, 1));
  await browser.close();
})();
