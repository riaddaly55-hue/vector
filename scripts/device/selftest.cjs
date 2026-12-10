// Self-test of the reference-device probe on THIS machine (development CPU, SwiftShader): it checks that
// `?bench=p1` and `?bench=p2` load, measure and produce complete JSON. It is not a device measurement and
// its numbers must never be reported as Chromebook results (scripts/device/README.md).
//
//   node scripts/device/selftest.cjs [out-dir]        (build frontend first: cd frontend && pnpm build)
const { chromium } = require("playwright");
const fs = require("fs");
const http = require("http");
const path = require("path");

const root = path.resolve(__dirname, "../..");
const dist = path.join(root, "frontend", "dist");
const outDir = process.argv[2] || null;
const MIME = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".woff": "font/woff", ".woff2": "font/woff2", ".webp": "image/webp", ".svg": "image/svg+xml" };
const server = http.createServer((req, res) => {
  const url = new URL(req.url, "http://x");
  let file = path.join(dist, decodeURIComponent(url.pathname));
  if (!file.startsWith(dist) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) file = path.join(dist, "index.html");
  res.writeHead(200, { "Content-Type": MIME[path.extname(file)] ?? "application/octet-stream" });
  fs.createReadStream(file).pipe(res);
});

const need = (cond, what) => {
  if (!cond) throw new Error(`probe self-test: ${what}`);
};

async function probe(browser, base, query, start) {
  const context = await browser.newContext({ viewport: { width: 1366, height: 768 } });
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  const requests = [];
  page.on("request", (r) => requests.push(new URL(r.url()).pathname));
  await page.goto(`${base}/${query}#token=selftest-token-0000000000000000000000000`);
  const panel = page.locator("#vx-device-probe");
  if (start) {
    await page.waitForSelector("#vx-device-probe[data-state=ready]", { timeout: 60000 });
    await panel.getByRole("button", { name: /^Start/ }).click();
  }
  await page.waitForSelector("#vx-device-probe[data-state=done]", { timeout: 120000, state: "attached" });
  const json = JSON.parse(await page.locator("#vx-device-probe pre").textContent());
  await context.close();
  return { json, errors, requests };
}

(async () => {
  await new Promise((r) => server.listen(0, "127.0.0.1", r));
  const base = `http://127.0.0.1:${server.address().port}`;
  const browser = await chromium.launch({ args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"] });
  try {
    const p1 = await probe(browser, base, "?bench=p1", false);
    need(p1.errors.length === 0, `page errors: ${p1.errors.join("; ")}`);
    need(p1.json.schema === "vector-device-probe/1" && p1.json.gate === "P-1", "P-1 schema");
    need(p1.json.startup.orb_first_frame_presented?.ms > 0, "P-1 has the presented first-frame mark");
    need(p1.json.startup.bytes.js.decoded > 0, "P-1 counts home-screen JavaScript");
    need(p1.json.startup.scripts.every((s) => !/probe/.test(s.path)), "P-1 excludes the probe's own chunk");
    need(p1.json.graphics.webgl2.available === true, "P-1 records WebGL2");
    need(p1.requests.every((r) => !r.startsWith("/api") && !r.startsWith("/ws")), "the probe calls no API");
    const p2 = await probe(browser, base, "?bench=p2&seconds=3", true);
    need(p2.errors.length === 0, `page errors: ${p2.errors.join("; ")}`);
    need(p2.json.gate === "P-2" && p2.json.p2.workload === "static-redraw", "P-2 schema");
    need(p2.json.p2.frames.frames > 10 && p2.json.p2.frames.interval_ms?.p95 > 0, "P-2 recorded frames");
    need(p2.json.p2.backing_store.width === 1366, "P-2 drew at device resolution");
    const brief = (r) => ({
      gate: r.gate,
      first_frame_presented_ms: r.startup.orb_first_frame_presented?.ms ?? null,
      js_decoded_bytes: r.startup.bytes.js.decoded,
      webgl2: r.graphics.webgl2.renderer ?? null,
      webgpu: r.graphics.webgpu.available,
      p2: r.p2 ? { fps: r.p2.frames.fps, p95_ms: r.p2.frames.interval_ms?.p95, gpu_timer: typeof r.p2.gpu_timer === "string" ? r.p2.gpu_timer : r.p2.gpu_timer.samples } : undefined,
    });
    if (outDir) {
      fs.mkdirSync(outDir, { recursive: true });
      fs.writeFileSync(path.join(outDir, "selftest-p1.json"), JSON.stringify(p1.json, null, 2));
      fs.writeFileSync(path.join(outDir, "selftest-p2.json"), JSON.stringify(p2.json, null, 2));
    }
    console.log(JSON.stringify({ machine: "development (SwiftShader) - NOT a device measurement", p1: brief(p1.json), p2: brief(p2.json) }));
  } finally {
    await browser.close();
    server.close();
  }
})().catch((e) => {
  console.error(e.message || e);
  process.exit(1);
});
