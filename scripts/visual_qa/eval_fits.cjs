// Re-score several fit JSONs with the *current* lab metric so candidates from different rounds
// are compared on equal terms.   node scripts/visual_qa/eval_fits.cjs <ref.json> <fit.json>...
const { chromium } = require("playwright");
const fs = require("fs");
const [refPath, ...fits] = process.argv.slice(2);
(async () => {
  const browser = await chromium.launch({ args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"] });
  const page = await browser.newPage({ viewport: { width: 460, height: 460 } });
  await page.goto(process.env.LAB_URL ?? "http://127.0.0.1:5175/core-lab.html");
  await page.waitForFunction(() => document.title === "lab-ready", null, { timeout: 60000 });
  await page.evaluate((r) => window.lab.setReference(r), JSON.parse(fs.readFileSync(refPath, "utf8")));
  for (const f of fits) {
    const j = JSON.parse(fs.readFileSync(f, "utf8"));
    const [r] = await page.evaluate(([v, l]) => window.lab.evaluate([v], l), [j.vector, j.look]);
    console.log(JSON.stringify({ fit: f.split("/").pop(), sheets: j.vector.length / 15, look: Boolean(j.look), ...Object.fromEntries(Object.entries(r).map(([k, v]) => [k, Number(v.toFixed(3))])) }));
  }
  await browser.close();
})();
