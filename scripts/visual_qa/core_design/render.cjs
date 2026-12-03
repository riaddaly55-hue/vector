// Render the Energy Core in the fitting lab (frontend/core-lab.html) for a list of jobs.
//
//   node scripts/visual_qa/core_design/render.cjs <jobs.json> <outdir> [--no-build] [--query silk=param&glass=unit]
// (default query silk=folds: the traced fold sheets)
//
// jobs.json: [{ "out": "name.png", "folds"?: Fold[], "shade"?: number[4], "look"?: number[12],
//              "layers"?: { "silk"?: bool, "shell"?: bool, "points"?: bool, "env"?: bool } }]
// "absorb"?: glass body opacity. Each job writes <out>.rgba: the raw premultiplied 460x460 RGBA drawing
// buffer (transparent clear), composited over the production backdrop by compose.py exactly as the
// browser does (rgb + plate * (1 - alpha)). Each image is the lab's 460x460 window around the orb (stage 586..1046 x 148..608), rendered
// with the production orb code (SwiftShader WebGL, DPR 1). Jobs run in order on one page, so
// folds/shade/look/layers persist from one job to the next unless a job sets them again.
const { chromium } = require("playwright");
const { execFileSync } = require("child_process");
const fs = require("fs");
const http = require("http");
const path = require("path");

const args = process.argv.slice(2);
const jobs = JSON.parse(fs.readFileSync(args[0], "utf8"));
const out = path.resolve(args[1] ?? "core-design");
const root = path.resolve(__dirname, "../../..");
const lab = path.join(out, "lab");
fs.mkdirSync(out, { recursive: true });
if (!args.includes("--no-build") || !fs.existsSync(path.join(lab, "core-lab.html"))) {
  execFileSync("pnpm", ["--dir", "frontend", "exec", "vite", "build", "--config", "../scripts/visual_qa/vite.lab.config.mjs", "--outDir", lab, "--logLevel", "warn"], { cwd: root, stdio: "inherit" });
}

const MIME = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".woff": "font/woff", ".woff2": "font/woff2" };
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
  const browser = await chromium.launch({ args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"] });
  const page = await browser.newPage({ viewport: { width: 460, height: 460 }, deviceScaleFactor: 1 });
  page.on("pageerror", (e) => console.error("pageerror:", e.message));
  // --query k=v&...: lab parameters (default silk=folds; e.g. silk=param for the production silk)
  const query = args.includes("--query") ? args[args.indexOf("--query") + 1] : "silk=folds";
  await page.goto(`${base}/core-lab.html?bg=0&${query}`);
  await page.waitForFunction(() => document.title === "lab-ready", null, { timeout: 60000 });
  for (const job of jobs) {
    await page.evaluate((j) => {
      if (j.layers) window.lab.layers(j.layers);
      if (j.look) window.lab.showFolds(null, j.look.slice(0, 4));
      if (j.folds || j.shade) window.lab.showFolds(j.folds ?? null, j.shade);
      if (j.lookFull) window.lab.show([], j.lookFull);
      if (j.absorb !== undefined) window.lab.absorb(j.absorb);
      window.lab.layers({});
    }, job);
    // raw premultiplied RGBA of the drawing buffer (exactly what the browser composites)
    const b64 = await page.evaluate(() => window.lab.readRGBA());
    fs.writeFileSync(path.join(out, job.out.replace(/\.png$/, ".rgba")), Buffer.from(b64, "base64"));
  }
  await browser.close();
  server.close();
  console.log(`rendered ${jobs.length} job(s) into ${out}`);
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
