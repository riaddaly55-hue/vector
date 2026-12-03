// Fit the complete orb material ("look", 12 numbers, see silk.ts `Look`) for a geometry from
// fit_core.cjs, then polish geometry and look together with small steps. Writes "look" and
// the refined "vector" back into the fit JSON.
//
//   node scripts/visual_qa/fit_shade.cjs <ref.json> <fit.json> [lookBudget=400] [jointBudget=600]
//
// Look: fresnel gain, fresnel power, edge gain, stipple gain, halo gain, stipple rows u, rows v,
//       shell rim gain, shell body gain, shell rim power, inner glow gain, point cloud gain.
const { chromium } = require("playwright");
const fs = require("fs");

const [refPath, fitPath, lookArg = "400", jointArg = "600"] = process.argv.slice(2);
const fit = JSON.parse(fs.readFileSync(fitPath, "utf8"));
const LOOK_BOUNDS = [[0.2, 2.5], [1.2, 6], [0, 1.5], [0, 0.8], [0, 0.4], [150, 900], [20, 140],
  [0.2, 2.5], [0, 0.3], [2, 9], [0, 0.15], [0, 2.5]];
const LOOK0 = [0.9, 2.6, 0.5, 0.22, 0, 520, 60, 1.1, 0.07, 5, 0, 1];
const PI = Math.PI;
const GEO_SPAN = [2 * PI, 2 * PI, 2 * PI, 0.9, 2 * PI, 2 * PI, 2 * PI, 2 * PI, 0.9, 2 * PI, 1, 0.85, 1, 2 * PI, 0];
let seed = 5;
const rand = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
const gauss = () => Math.sqrt(-2 * Math.log(rand() + 1e-12)) * Math.cos(2 * Math.PI * rand());
const clampLook = (x) => x.map((v, j) => Math.min(LOOK_BOUNDS[j][1], Math.max(LOOK_BOUNDS[j][0], v)));

(async () => {
  const browser = await chromium.launch({ args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"] });
  const page = await browser.newPage({ viewport: { width: 460, height: 460 } });
  await page.goto(process.env.LAB_URL ?? "http://127.0.0.1:5175/core-lab.html");
  await page.waitForFunction(() => document.title === "lab-ready", null, { timeout: 60000 });
  await page.evaluate((r) => window.lab.setReference(r), JSON.parse(fs.readFileSync(refPath, "utf8")));
  const score = async (vec, look) => (await page.evaluate(([v, l]) => window.lab.evaluate([v], l), [vec, look]))[0];

  let look = fit.look ?? LOOK0;
  let vec = fit.vector;
  let best = await score(vec, look);
  console.log(`start ${best.score.toFixed(3)}`);
  let sigma = 0.2;
  for (let i = 0; i < Number(lookArg); i++) {
    const cand = clampLook(look.map((v, j) => v + gauss() * sigma * (LOOK_BOUNDS[j][1] - LOOK_BOUNDS[j][0]) * 0.3));
    const s = await score(vec, cand);
    if (s.score > best.score) { look = cand; best = s; sigma = Math.min(0.5, sigma * 1.3); } else sigma = Math.max(0.02, sigma * 0.95);
  }
  console.log(`look ${best.score.toFixed(3)}`);
  sigma = 0.06;
  for (let i = 0; i < Number(jointArg); i++) {
    const v2 = vec.map((v, j) => v + gauss() * sigma * GEO_SPAN[j % 15] * 0.25);
    const l2 = clampLook(look.map((v, j) => v + gauss() * sigma * (LOOK_BOUNDS[j][1] - LOOK_BOUNDS[j][0]) * 0.15));
    const s = await score(v2, l2);
    if (s.score > best.score) { vec = v2; look = l2; best = s; sigma = Math.min(0.2, sigma * 1.3); } else sigma = Math.max(0.01, sigma * 0.96);
  }
  console.log(`joint ${JSON.stringify(best)}`);
  fit.vector = vec.map((x) => Number(x.toFixed(4)));
  fit.look = look.map((x) => Number(x.toFixed(3)));
  fit.score = best;
  fs.writeFileSync(fitPath, JSON.stringify(fit, null, 1));
  await browser.close();
})();
