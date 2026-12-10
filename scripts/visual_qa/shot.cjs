const { chromium } = require("playwright");
(async () => {
  // usage: node shot.cjs <baseUrl> <token> <out.png> [waitMs]
  const [base, token, out, wait = "2500"] = process.argv.slice(2);
  const browser = await chromium.launch({ args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
  const page = await browser.newPage({ viewport: { width: 1600, height: 900 }, deviceScaleFactor: 1 });
  const errors = [];
  page.on("console", (m) => { if (m.type() === "error" || m.type() === "warning") errors.push(`${m.type()}: ${m.text()}`); });
  page.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`));
  await page.goto(`${base}/#token=${token}`);
  await page.waitForTimeout(Number(wait));
  const info = await page.evaluate(() => ({
    view: document.querySelector(".vx-viewport")?.getAttribute("data-view") ?? null,
    renderer: document.querySelector(".vx-orb-layer")?.getAttribute("data-orb-renderer") ?? null,
    state: document.querySelector(".vx-core-box")?.getAttribute("data-state") ?? null,
  }));
  await page.screenshot({ path: out });
  console.log(JSON.stringify({ ...info, errors }));
  await browser.close();
})();
