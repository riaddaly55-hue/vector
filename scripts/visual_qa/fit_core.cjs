// Fit the Energy Core silk parameters to the reference image.
//
//   node scripts/visual_qa/fit_core.cjs <ref.json> <out.json> [sheets=2] [budget=1500] [seed=1]
//
// ref.json: 230×230 luminance values of the reference orb window (stage 586..1046 × 148..608,
// 2× box-downsampled). Requires the Vite dev server (LAB_URL, default :5174/core-lab.html).
// Strategy: random search over the parameter box, then (1+1)-ES with 1/5-rule step control
// from the best few candidates. Score = weighted luminance, gradient and coarse-light correlation inside the orb interior.
const { chromium } = require("playwright");
const fs = require("fs");

const [refPath, outPath, sheetsArg = "2", budgetArg = "1500", seedArg = "1"] = process.argv.slice(2);
const SHEETS = Number(sheetsArg);
const BUDGET = Number(budgetArg);
let seed = Number(seedArg);
const rand = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
const gauss = () => Math.sqrt(-2 * Math.log(rand() + 1e-12)) * Math.cos(2 * Math.PI * rand());

const PI = Math.PI;
// [min, max] per sheet parameter (see silk.ts SheetParams order)
const BOX = [
  [-PI, PI], [-PI, PI], [-PI, PI], [0, 0.9], [0, 2 * PI],
  [-PI, PI], [-PI, PI], [-PI, PI], [0, 0.9], [0, 2 * PI],
  [-0.5, 0.5], [0, 0.85], [-0.5, 0.5], [0, 2 * PI], [1, 3.49],
];
const bounds = Array.from({ length: SHEETS }, () => BOX).flat();
const clamp = (v, i) => Math.min(bounds[i][1], Math.max(bounds[i][0], v));
const randomVec = () => bounds.map(([a, b]) => a + (b - a) * rand());

(async () => {
  const browser = await chromium.launch({ args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"] });
  const page = await browser.newPage({ viewport: { width: 460, height: 460 } });
  await page.goto(process.env.LAB_URL ?? "http://127.0.0.1:5174/core-lab.html");
  await page.waitForFunction(() => document.title === "lab-ready", null, { timeout: 60000 });
  await page.evaluate((r) => window.lab.setReference(r), JSON.parse(fs.readFileSync(refPath, "utf8")));
  const evalBatch = (vs) => page.evaluate((x) => window.lab.evaluate(x), vs);

  let used = 0;
  const t0 = Date.now();
  const pool = [];
  // Optional warm start: SEED_FROM=<previous out.json> (same sheet count) joins the pool.
  if (process.env.SEED_FROM) {
    const prev = JSON.parse(fs.readFileSync(process.env.SEED_FROM, "utf8")).vector;
    if (prev.length === bounds.length) pool.push({ v: prev, s: (await evalBatch([prev]))[0].score });
  }
  const nRandom = Math.floor(BUDGET * 0.4);
  while (used < nRandom) {
    const batch = Array.from({ length: 20 }, randomVec);
    const res = await evalBatch(batch);
    used += batch.length;
    batch.forEach((v, i) => pool.push({ v, s: res[i].score }));
  }
  pool.sort((a, b) => b.s - a.s);
  console.log(`random: ${used} evals in ${((Date.now() - t0) / 1000).toFixed(0)} s, best ${pool[0].s.toFixed(3)}`);

  const starts = pool.slice(0, 4);
  const perStart = Math.floor((BUDGET - used) / starts.length);
  let best = starts[0];
  for (const start of starts) {
    let cur = { ...start };
    let sigma = 0.25;
    let succ = 0;
    for (let it = 0; it < perStart; it += 10) {
      const batch = Array.from({ length: 10 }, () => cur.v.map((x, i) => clamp(x + gauss() * sigma * (bounds[i][1] - bounds[i][0]) * 0.25, i)));
      const res = await evalBatch(batch);
      used += batch.length;
      let improved = 0;
      res.forEach((r, i) => {
        if (r.score > cur.s) { cur = { v: batch[i], s: r.score }; improved++; }
      });
      succ = improved;
      sigma *= succ >= 2 ? 1.25 : succ === 0 ? 0.82 : 1;
      sigma = Math.max(0.01, Math.min(0.6, sigma));
    }
    console.log(`refine from ${start.s.toFixed(3)} -> ${cur.s.toFixed(3)}`);
    if (cur.s > best.s) best = cur;
  }
  const detail = (await evalBatch([best.v]))[0];
  console.log(`best ${JSON.stringify(detail)} after ${used} evals, ${((Date.now() - t0) / 1000).toFixed(0)} s`);
  fs.writeFileSync(outPath, JSON.stringify({ score: detail, vector: best.v.map((x) => Number(x.toFixed(4))) }, null, 1));
  await browser.close();
})();
