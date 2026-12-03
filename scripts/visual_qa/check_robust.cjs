// Overfitting check: score a fit across the poses the live renderer actually animates through
// (orb sway up to ±0.1 rad yaw / ±0.04 rad pitch, silk animation time 0–20 s) and save a
// contact sheet of those renders.   node scripts/visual_qa/check_robust.cjs <ref.json> <fit.json> <sheet.png>
const { chromium } = require("playwright");
const fs = require("fs");
const [refPath, fitPath, sheet] = process.argv.slice(2);
const POSES = [[0, 0, 0], [0.1, 0.04, 3], [-0.1, -0.04, 6], [0.05, -0.02, 10], [-0.07, 0.03, 15], [0.1, 0, 20]];
(async () => {
  const fit = JSON.parse(fs.readFileSync(fitPath, "utf8"));
  const browser = await chromium.launch({ args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"] });
  const page = await browser.newPage({ viewport: { width: 460, height: 460 } });
  await page.goto(process.env.LAB_URL ?? "http://127.0.0.1:5175/core-lab.html");
  await page.waitForFunction(() => document.title === "lab-ready", null, { timeout: 60000 });
  await page.evaluate((r) => window.lab.setReference(r), JSON.parse(fs.readFileSync(refPath, "utf8")));
  const shots = [];
  const scores = [];
  for (const [yaw, pitch, time] of POSES) {
    await page.evaluate(([y, p, t]) => window.lab.setPose(y, p, t), [yaw, pitch, time]);
    const [r] = await page.evaluate(([v, l]) => window.lab.evaluate([v], l), [fit.vector, fit.look]);
    scores.push({ yaw, pitch, time, score: Number(r.score.toFixed(3)), grad: Number(r.grad.toFixed(3)), mean: Number(r.mean.toFixed(1)) });
    await page.evaluate(([v, l]) => window.lab.show(v, l), [fit.vector, fit.look]);
    shots.push((await page.screenshot()).toString("base64"));
  }
  console.log(JSON.stringify(scores));
  const html = `<body style="margin:0;background:#000;display:grid;grid-template-columns:repeat(3,460px)">${shots.map((b, i) => `<div style="position:relative"><img src="data:image/png;base64,${b}"><span style="position:absolute;left:8px;top:6px;color:#fff;font:14px sans-serif">yaw ${POSES[i][0]} pitch ${POSES[i][1]} t=${POSES[i][2]}s score ${scores[i].score}</span></div>`).join("")}</body>`;
  const sp = await browser.newPage({ viewport: { width: 1380, height: 920 } });
  await sp.setContent(html);
  await sp.screenshot({ path: sheet });
  await browser.close();
})();
