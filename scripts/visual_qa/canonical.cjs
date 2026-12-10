// Deterministic capture of the REAL production build (frontend/dist) in its canonical reference state.
//
//   node scripts/visual_qa/canonical.cjs <out.png> [options]
//     --view home|workspaces
//                         home: the idle home screen the app opens on (Orb, clock, date); workspaces (default):
//                         the dashboard, opened from home with a click on the Orb as the owner does
//     --fixture <file>    QA fixture in scripts/visual_qa/fixtures (default reference-dashboard.json;
//                         home-idle.json for the official home reference)
//     --size 1600x900     viewport in CSS px (default 1600x900)
//     --dpr 1             device scale factor (default 1)
//     --lang en|ar        UI language (default en)
//     --still 0           animation phase in seconds, frozen through the app's ?still= canonical mode
//                         (default 0 = the fitted rest pose); "live" leaves the animation running
//     --advance 100       ms of fake time to run after load (default 100)
//     --screen <id>       open a design-sheet screen by clicking its real HUD entry point (SCREEN_ENTRY)
//     --drawer <kind>     open a dashboard drawer the same way (DRAWER_ENTRY: system, modules, guardian, graph,
//                         chat); chat merges fixtures/chat-drawer.json, turns chat on and answers the chat socket
//                         with 'ready' (mock records only, no model is called)
//     --hover <selector>  move the pointer over this element before the capture (hover states)
//     --state <s>         core state pushed over the mocked event stream (default from fixture)
//     --tier <t>          override the recommended HUD tier in the fixture (static|low|balanced|ultra)
//     --renderer <r>      auto (default) | webgl1 | img: force the Orb renderer's WebGL1 path or its <img>
//                         fallback by making canvas.getContext() return null for the blocked context types
//     --boxes <file>      also write the layout boxes of the HUD elements in BOX_SELECTORS (rtl_check.cjs)
//     --resize-from WxH   load at this viewport, then resize the live page to --size before capturing
//                         (checks the resize path against a fresh load at --size)
//
// What makes it deterministic:
//   * API responses and WebSocket events come from the fixture through Playwright interception; the
//     fixture data never ships with the app, and the app code is unchanged.
//   * The app's ?still=<t> canonical mode freezes the waveform at animation time t (it changes rendering
//     only); the Orb has no motion yet (motion phase 0 = the unmodified art). Date, timers and
//     requestAnimationFrame are faked (Playwright clock), so the clock text and polling are identical on
//     every run.
//   * Fixed viewport, device scale, timezone, locale, colour scheme and the same Chromium/SwiftShader.
const { chromium } = require("playwright");
const fs = require("fs");
const http = require("http");
const path = require("path");

const args = process.argv.slice(2);
const out = args[0];
const opt = (name, def) => {
  const i = args.indexOf(`--${name}`);
  return i > 0 ? args[i + 1] : def;
};
const root = path.resolve(__dirname, "../..");
const fixtureDir = path.join(__dirname, "fixtures");
const fixture = JSON.parse(fs.readFileSync(path.join(fixtureDir, opt("fixture", "reference-dashboard.json")), "utf8"));
const [W, H] = opt("size", "1600x900").split("x").map(Number);
const FROM = opt("resize-from", "");
const [W0, H0] = FROM ? FROM.split("x").map(Number) : [W, H];
const DPR = Number(opt("dpr", "1"));
const LANG = opt("lang", "en");
const ADVANCE = Number(opt("advance", "100"));
const STILL = opt("still", "0");
const SCREEN = opt("screen", "");
const DRAWER = opt("drawer", "");
const HOVER = opt("hover", "");
const STATE = opt("state", "");
const TIER = opt("tier", "");
const VIEW = opt("view", "workspaces");
const RENDERER = opt("renderer", "auto");
if (!["home", "workspaces"].includes(VIEW)) throw new Error(`--view must be home or workspaces, not ${VIEW}`);
if (!["auto", "webgl1", "img"].includes(RENDERER)) throw new Error(`--renderer must be auto, webgl1 or img, not ${RENDERER}`);
const dist = path.join(root, "frontend", "dist");
// Real HUD entry points (language-independent selectors) that open each design-sheet screen.
const SCREEN_ENTRY = {
  research: [".vx-rail-item:nth-child(2)"],
  agents: [".vx-top-icons button:nth-child(1)"],
  device: [".vx-rail-item:nth-child(4)"],
  planner: [".vx-rail-item:nth-child(5)"],
  memory: [".vx-rail-item:nth-child(6)"],
  models: [".vx-rail-item:nth-child(7)"],
  explain3d: [".vx-top-icons button:nth-child(2)"],
  proactive: [".vx-top-icons button:nth-child(3)"],
  settings: [".vx-top-icons button:nth-child(4)"],
  performance: ["[data-testid=activity-panel] .vx-more"],
  core: [".vx-core-open"],
  perception: [".vx-top-icons button:nth-child(1)", ".vx-tile[data-cap='tools.vision']"],
  platforms: [".vx-top-icons button:nth-child(4)", ".vx-win[data-screen=settings] .vx-win-tab:nth-child(6)"],
};

// Real HUD entry points of the dashboard drawers, and the element that shows each drawer is ready.
const DRAWER_ENTRY = {
  system: ["[data-testid=system-panel] .vx-more", ".vx-drawer .vx-kv"],
  modules: ["[data-testid=modules-panel] .vx-more", ".vx-drawer .vx-cap-list"],
  guardian: ["[data-testid=tasks-panel] .vx-more", ".vx-drawer .vx-kv"],
  graph: ["[data-testid=knowledge-panel] .vx-icon-btn", ".vx-drawer .vx-graph"],
  chat: [".vx-send", ".vx-drawer [data-testid=chat-log] .vx-chat-verify"],
};
if (DRAWER && !DRAWER_ENTRY[DRAWER]) throw new Error(`unknown drawer ${DRAWER}; one of ${Object.keys(DRAWER_ENTRY).join(", ")}`);
const chatFixture = DRAWER === "chat" ? JSON.parse(fs.readFileSync(path.join(fixtureDir, "chat-drawer.json"), "utf8")) : null;

// HUD elements whose layout rtl_check.cjs verifies (element box and the box of its text content).
const BOX_SELECTORS = [
  ".vx-panel", ".vx-rail-item", ".vx-dock > button", ".vx-dock-sep", ".vx-link-dot",
  ".vx-logo-box", ".vx-logo", ".vx-top-meta", ".vx-top-icons", ".vx-top-sep", ".vx-date", ".vx-clock",
  ".vx-core-box", ".vx-command", ".vx-command input", ".vx-mic", ".vx-send",
  ".vx-panel-head h2", ".vx-sys-label", ".vx-meter", ".vx-sys-val", ".vx-module-name", ".vx-module-state", ".vx-task-name",
];
const BOXES = opt("boxes", "");

const resolveBody = (v) => (typeof v === "string" && v.startsWith("@") ? JSON.parse(fs.readFileSync(path.join(fixtureDir, v.slice(1)), "utf8")) : v);
const routes = Object.fromEntries(Object.entries(fixture.routes).map(([k, v]) => [k, resolveBody(v)]));
if (TIER && routes["/system/status"]) routes["/system/status"].hardware.recommended_hud_tier = TIER;
if (chatFixture) {
  Object.assign(routes, chatFixture.routes);
  routes["/system/status"] = { ...routes["/system/status"], chat_enabled: true };
}
const events = STATE ? fixture.events.map((e) => (e.topic === "core.state" ? { ...e, payload: { state: STATE } } : e)) : fixture.events;

const MIME = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".woff": "font/woff", ".woff2": "font/woff2", ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp" };
const server = http.createServer((req, res) => {
  const url = new URL(req.url, "http://x");
  let file = path.join(dist, decodeURIComponent(url.pathname));
  if (!file.startsWith(dist) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) file = path.join(dist, "index.html");
  res.writeHead(200, { "Content-Type": MIME[path.extname(file)] ?? "application/octet-stream" });
  fs.createReadStream(file).pipe(res);
});

(async () => {
  await new Promise((r) => server.listen(0, "127.0.0.1", r));
  const base = `http://127.0.0.1:${server.address().port}`;
  const browser = await chromium.launch({ args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--font-render-hinting=none"] });
  const context = await browser.newContext({
    viewport: { width: W0, height: H0 },
    deviceScaleFactor: DPR,
    timezoneId: fixture.timezone,
    locale: LANG === "ar" ? "ar" : "en-US",
    colorScheme: "dark",
    reducedMotion: "no-preference",
  });
  // Install slightly before the fixture time, then pause exactly on it: time only moves on runFor().
  const t0 = new Date(fixture.clock);
  await context.clock.install({ time: new Date(t0.getTime() - 1000) });
  await context.clock.pauseAt(t0);
  await context.addInitScript((lang) => localStorage.setItem("vector.lang", lang), LANG);
  if (chatFixture) await context.addInitScript((id) => localStorage.setItem("vector.chat.active", id), chatFixture.active);
  if (RENDERER !== "auto") {
    await context.addInitScript((mode) => {
      const blocked = mode === "img" ? ["webgl2", "webgl", "experimental-webgl"] : ["webgl2"];
      const get = HTMLCanvasElement.prototype.getContext;
      HTMLCanvasElement.prototype.getContext = function (type, ...rest) {
        return blocked.includes(type) ? null : get.call(this, type, ...rest);
      };
    }, RENDERER);
  }
  if (process.env.QA_DEBUG) {
    await context.addInitScript(() => {
      const raf = window.requestAnimationFrame.bind(window);
      window.requestAnimationFrame = (cb) => raf((t) => { window.__qaFrames = (window.__qaFrames ?? 0) + 1; cb(t); });
    });
  }
  await context.route("**/api/v1/**", async (route) => {
    const url = new URL(route.request().url());
    const p = url.pathname.replace(/^\/api\/v1/, "");
    if (route.request().method() === "POST") return route.fulfill({ json: { status: "approved" } });
    if (p in routes) return route.fulfill({ json: routes[p] });
    return route.fulfill({ status: 404, json: { detail: "not in QA fixture" } });
  });
  await context.routeWebSocket(/\/api\/v1\/events/, (ws) => {
    ws.onMessage(() => undefined);
    for (const e of events) ws.send(JSON.stringify(e));
  });
  if (chatFixture) {
    await context.routeWebSocket(/\/api\/v1\/chat/, (ws) => {
      ws.onMessage(() => undefined);
      ws.send(JSON.stringify({ type: "ready" }));
    });
  }
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => m.type() === "error" && !/GPU stall|ReadPixels/.test(m.text()) && errors.push(m.text()));
  await page.goto(`${base}/${STILL === "live" ? "" : `?still=${STILL}`}#token=${fixture.token}`);
  await page.waitForSelector(".vx-home .vx-orb-hit", { timeout: 30000 });
  if (VIEW === "workspaces") {
    await page.click(".vx-orb-hit");
    await page.waitForSelector("[data-testid=core-load]", { timeout: 30000 });
  }
  await page.waitForFunction(() => document.querySelector(".vx-orb-layer")?.getAttribute("data-orb-ready") === "true", null, { timeout: 30000 });
  // Fonts load on first use; wait for the faces this view uses, then for every pending load.
  await page.evaluate(() => Promise.all(["300 28px Roboto", "400 14px Roboto", "400 14px Inter"].map((f) => document.fonts.load(f))).then(() => document.fonts.ready));
  if (FROM) {
    await page.waitForTimeout(500);
    await page.setViewportSize({ width: W, height: H });
  }
  if (SCREEN) {
    const steps = SCREEN_ENTRY[SCREEN];
    if (!steps) throw new Error(`unknown screen ${SCREEN}; one of ${Object.keys(SCREEN_ENTRY).join(", ")}`);
    for (const sel of steps) await page.click(sel);
    await page.waitForSelector(`.vx-win[data-screen=${SCREEN}]`, { timeout: 10000 });
    if (SCREEN === "core") await page.waitForFunction(() => [...document.querySelectorAll(".vx-state-orb img")].filter((i) => i.complete && i.naturalWidth > 0).length === 6, null, { timeout: 60000 });
  }
  if (DRAWER) {
    const [entry, ready] = DRAWER_ENTRY[DRAWER];
    if (DRAWER === "chat") await page.waitForSelector(".vx-send:not(:disabled)", { timeout: 10000 });
    await page.click(entry);
    await page.waitForSelector(ready, { timeout: 10000 });
  }
  if (HOVER) await page.hover(HOVER);
  // Let ResizeObservers / layout settle while fake time is paused, so every animation loop has
  // (re)started at exactly the fixture time before it is advanced.
  await page.waitForTimeout(800);
  const before = await page.evaluate(() => ({ now: performance.now(), frames: window.__qaFrames ?? 0 }));
  await page.clock.runFor(ADVANCE);
  const after = await page.evaluate(() => ({ now: performance.now(), frames: window.__qaFrames ?? 0 }));
  if (process.env.QA_DEBUG) console.error(JSON.stringify({ before, after }));
  await page.waitForTimeout(1300); // CSS transitions run on real time
  await page.screenshot({ path: out });
  if (BOXES) {
    const boxes = await page.evaluate((sels) => {
      const r1 = (v) => Math.round(v * 10) / 10;
      const rect = (b) => [r1(b.left), r1(b.top), r1(b.right), r1(b.bottom)];
      return Object.fromEntries(sels.map((s) => [s, [...document.querySelectorAll(s)].map((e) => {
        const range = document.createRange();
        range.selectNodeContents(e);
        return { box: rect(e.getBoundingClientRect()), text: e.textContent ? rect(range.getBoundingClientRect()) : null };
      })]));
    }, BOX_SELECTORS);
    fs.writeFileSync(BOXES, JSON.stringify({ size: [W, H], lang: LANG, screen: SCREEN || null, boxes }, null, 1));
  }
  const orb = await page.evaluate(() => {
    const layer = document.querySelector(".vx-orb-layer");
    const frame = layer?.getAttribute("data-orb-frame");
    const canvas = layer?.querySelector("canvas");
    // The <img> fallback declares no frame. Chromium draws a replaced element into its pixel-snapped rect
    // (each edge of the CSS box rounded to a whole device pixel), so that rect is the frame it shows; the
    // exact CSS box is reported beside it (Day 1 measurement: docs/verification/phase-c-day-1.md).
    const img = layer?.querySelector("img.vx-orb-img");
    const d = window.devicePixelRatio;
    const imgBox = img && img.naturalWidth ? (({ left, top, right, bottom }) => [left * d, top * d, right * d, bottom * d])(img.getBoundingClientRect()) : null;
    const imgFrame = imgBox
      ? (([l, t, r, b]) => [Math.round(l), Math.round(t), (Math.round(r) - Math.round(l)) / img.naturalWidth, (Math.round(b) - Math.round(t)) / img.naturalHeight])(imgBox)
      : null;
    return {
      renderer: layer?.getAttribute("data-orb-renderer") ?? null,
      ready: layer?.getAttribute("data-orb-ready") === "true",
      // device px: art pixel (u, v) edge lands at origin + scale · (u, v)
      frame: frame ? frame.split(",").map(Number) : imgFrame,
      frameSource: frame ? "data-orb-frame" : imgFrame ? "img-pixel-snapped-rect" : null,
      imgBox,
      canvas: canvas ? [canvas.width, canvas.height] : null,
      view: document.querySelector(".vx-viewport")?.getAttribute("data-view") ?? null,
      roboto: document.fonts.check("300 28px Roboto") && document.fonts.check("400 14px Roboto"),
      glRenderer: (() => {
        const gl = document.createElement("canvas").getContext("webgl");
        const ext = gl?.getExtension("WEBGL_debug_renderer_info");
        return gl ? String(gl.getParameter(ext ? ext.UNMASKED_RENDERER_WEBGL : gl.RENDERER)) : null;
      })(),
    };
  });
  console.log(JSON.stringify({ out, view: VIEW, size: `${W}x${H}`, resizedFrom: FROM || null, dpr: DPR, lang: LANG, still: STILL, screen: SCREEN || null, drawer: DRAWER || null, hover: HOVER || null, forced: RENDERER, orb, errors }));
  await browser.close();
  server.close();
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
