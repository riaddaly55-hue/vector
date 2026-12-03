const { chromium } = require("playwright");
(async () => {
  const browser = await chromium.launch({ args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"] });
  const page = await browser.newPage({ viewport: { width: 1200, height: 900 }, deviceScaleFactor: 1 });
  const errs = [];
  page.on("pageerror", (e) => errs.push(e.message));
  page.on("console", (m) => m.type() === "error" && errs.push(m.text()));
  await page.goto("process.env.GALLERY_URL ?? "http://127.0.0.1:5173/core-gallery.html"");
  await page.waitForTimeout(4000);
  await page.screenshot({ path: process.argv[2], fullPage: true });
  console.log(JSON.stringify(errs));
  await browser.close();
})();
