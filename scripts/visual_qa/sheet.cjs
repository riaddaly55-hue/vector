// Capture the design-sheet QA harness (frontend/sheet-qa.html: the production screen components at
// scale 1 at their sheet positions) and compare it with the reference sheet tile by tile.
//
//   node scripts/visual_qa/sheet.cjs <outdir> [--lang en|ar] [--still 0] [--no-build]
//
// The harness is built with the lab Vite config into <outdir>/lab, served locally and captured at
// 1536x1024, DPR 1, in Chromium (SwiftShader WebGL for the Core States frames). QA data comes from
// fixtures/reference-dashboard.json (+ capabilities.json) and fixtures/reference-sheet.json,
// injected as window.__VX_QA__; it is never part of the application build.
const { chromium } = require("playwright");
const { execFileSync } = require("child_process");
const fs = require("fs");
const http = require("http");
const path = require("path");

const args = process.argv.slice(2);
const out = path.resolve(args[0] ?? "sheet-qa");
const opt = (name, def) => {
  const i = args.indexOf(`--${name}`);
  return i > 0 ? args[i + 1] : def;
};
const LANG = opt("lang", "en");
const STILL = opt("still", "0");
const root = path.resolve(__dirname, "../..");
const lab = path.join(out, "lab");
const fx = (f) => JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", f), "utf8"));

if (!args.includes("--no-build")) {
  execFileSync("pnpm", ["--dir", "frontend", "exec", "vite", "build", "--config", "../scripts/visual_qa/vite.lab.config.mjs", "--outDir", lab, "--logLevel", "warn"], { cwd: root, stdio: "inherit" });
}

const dash = fx("reference-dashboard.json");
const sheet = fx("reference-sheet.json");
const qa = { status: dash.routes["/system/status"], caps: fx("capabilities.json"), approvals: sheet.approvals, coreState: sheet.coreState };

const MIME = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".woff": "font/woff", ".woff2": "font/woff2", ".svg": "image/svg+xml", ".png": "image/png" };
const server = http.createServer((req, res) => {
  const file = path.join(lab, decodeURIComponent(new URL(req.url, "http://x").pathname));
  if (!file.startsWith(lab) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) {
    res.writeHead(404);
    return res.end();
  }
  res.writeHead(200, { "Content-Type": MIME[path.extname(file)] ?? "application/octet-stream" });
  fs.createReadStream(file).pipe(res);
});

(async () => {
  await new Promise((r) => server.listen(0, "127.0.0.1", r));
  const base = `http://127.0.0.1:${server.address().port}`;
  const browser = await chromium.launch({ args: ["--font-render-hinting=none", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"] });
  const page = await browser.newPage({ viewport: { width: 1536, height: 1024 }, deviceScaleFactor: 1, timezoneId: "UTC", locale: "en-US", colorScheme: "dark" });
  page.on("pageerror", (e) => console.error("pageerror:", e.message));
  await page.addInitScript((d) => { window.__VX_QA__ = d; }, qa);
  await page.goto(`${base}/sheet-qa.html?still=${STILL}&lang=${LANG}`);
  await page.evaluate(() => document.fonts.ready);
  // the Core States frames are rendered once by the production core renderer (or CSS fallbacks)
  await page.waitForFunction(() => [...document.querySelectorAll(".vx-state-orb img")].filter((i) => i.complete && i.naturalWidth > 0).length === 6, null, { timeout: 60000 });
  await page.waitForTimeout(300);
  fs.mkdirSync(out, { recursive: true });
  const shot = path.join(out, `sheet-live${LANG === "ar" ? "-ar" : ""}.png`);
  await page.screenshot({ path: shot });
  await browser.close();
  server.close();
  console.log("captured", shot);
  if (LANG === "en") {
    execFileSync("python3", [path.join(__dirname, "sheet_compare.py"), path.join(root, "docs/design/reference/hud-design-sheet-1536x1024.jpg"), shot, path.join(out, "tiles")], { stdio: "inherit" });
  }
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
