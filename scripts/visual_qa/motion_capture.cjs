// Frame-by-frame capture of motion sequences in the REAL production build (frontend/dist).
//
//   node scripts/visual_qa/motion_capture.cjs <out-dir> --sequence <name> [options]
//     --sequence idle       the home screen from the first frame: startup ramp, then the Orb at rest
//                wake       home -> Ctrl+K: the five-stage wake sequence into the workspaces
//                home       workspaces -> Esc: the return to the minimal home screen
//                workspace  workspaces -> open Research from the side rail -> Esc closes it
//                command    workspaces -> "Vector, open Research" typed in the command bar -> Esc
//                drawer     workspaces -> the System details dialog opens and closes
//                press      a dock button pressed and released (press compression, spring release)
//                nav        rail: Research, Esc back to the dashboard, then Agents (the active light travels)
//                states     the Orb through the Core states (idle, thinking, responding, alert, error)
//                timing     real time, no fake clock: frame intervals of the Orb at rest and during a wake
//     --fps 30              capture rate (default 30; idle 15)
//     --seconds <s>         length of the idle and states sequences
//     --lang en|ar          UI language (default en)
//     --size 1600x900       viewport (default 1600x900)
//     --dpr 1               device scale factor
//     --reduced             emulate prefers-reduced-motion: reduce
//     --tier <t>            Settings > Core style before load (auto|ultra|balanced|low|static; default auto)
//     --cpu <n>             CPU throttling rate for the timing sequence (DevTools emulation, default 1)
//
// Every sequence except `timing` runs on Playwright's fake clock with `?motionqa`, which pauses each
// animation as it starts and drives it from the page clock (src/motion/qa.ts); each step advances the clock
// by one frame, waits until the page stops changing (React commits on a real-time message channel), moves
// every animation to the page clock and takes a screenshot. Two runs of the same sequence then give the same
// probes and the same frames, with one measured residual: while a window scales (the workspace close,
// frames 51-57 of 76) its outermost antialiased pixel column can differ (up to 79 of 255, one column) and
// its content by 1 level of 255 (consistent with Chromium's compositor choosing that layer's raster scale in real time;
// the probes are equal) - docs/verification/phase-c-day-2-motion.md. Per frame it records the
// Orb's device frame and motion parameters, the controller's state, the running animations and the
// effective opacity and transform of the interface elements in TRACK (frames.json). Analyse with
// motion_report.py. Mock API data only (fixtures/); no model or sensor is ever used.
const { chromium } = require("playwright");
const fs = require("fs");
const http = require("http");
const path = require("path");

const args = process.argv.slice(2);
const outDir = args[0];
const opt = (name, def) => {
  const i = args.indexOf(`--${name}`);
  return i > 0 ? args[i + 1] : def;
};
const flag = (name) => args.includes(`--${name}`);
const SEQ = opt("sequence", "idle");
const SEQS = ["idle", "wake", "home", "workspace", "command", "drawer", "press", "nav", "states", "timing"];
if (!outDir || !SEQS.includes(SEQ)) throw new Error(`usage: motion_capture.cjs <out-dir> --sequence ${SEQS.join("|")}`);
const FPS = Number(opt("fps", SEQ === "idle" ? "15" : "30"));
const SECONDS = Number(opt("seconds", SEQ === "idle" ? "8" : SEQ === "states" ? "14" : "3"));
const LANG = opt("lang", "en");
const [W, H] = opt("size", "1600x900").split("x").map(Number);
const DPR = Number(opt("dpr", "1"));
const REDUCED = flag("reduced");
const TIER = opt("tier", "auto");
const CPU = Number(opt("cpu", "1"));
const root = path.resolve(__dirname, "../..");
const dist = path.join(root, "frontend", "dist");
const fixtureDir = path.join(__dirname, "fixtures");
const fixture = JSON.parse(fs.readFileSync(path.join(fixtureDir, "reference-dashboard.json"), "utf8"));
const resolveBody = (v) => (typeof v === "string" && v.startsWith("@") ? JSON.parse(fs.readFileSync(path.join(fixtureDir, v.slice(1)), "utf8")) : v);
const routes = Object.fromEntries(Object.entries(fixture.routes).map(([k, v]) => [k, resolveBody(v)]));

// Interface elements whose visibility is followed frame by frame (abrupt-change and exit checks).
const TRACK = {
  homeClock: ".vx-home .vx-home-time",
  top: ".vx-top",
  rail: ".vx-rail",
  system: "[data-testid=system-panel]",
  activity: "[data-testid=activity-panel]",
  modules: "[data-testid=modules-panel]",
  intelligence: "[data-testid=intelligence-panel]",
  tasks: "[data-testid=tasks-panel]",
  knowledge: "[data-testid=knowledge-panel]",
  command: ".vx-command",
  dock: ".vx-dock",
  window: ".vx-win",
  screenLayer: ".vx-screen-layer::before",
  drawer: ".vx-drawer",
  drawerScrim: ".vx-drawer-backdrop::before",
  dockActive: ".vx-dock button[aria-current=page]",
  railActive: ".vx-rail-item[aria-current=page]",
  railGlide: ".vx-rail .vx-glide",
  dockGlide: ".vx-dock .vx-glide",
  pressed: ".vx-dock button:nth-of-type(2)",
};

const MIME = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".woff": "font/woff", ".woff2": "font/woff2", ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp" };
const server = http.createServer((req, res) => {
  const url = new URL(req.url, "http://x");
  let file = path.join(dist, decodeURIComponent(url.pathname));
  if (!file.startsWith(dist) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) file = path.join(dist, "index.html");
  res.writeHead(200, { "Content-Type": MIME[path.extname(file)] ?? "application/octet-stream" });
  fs.createReadStream(file).pipe(res);
});

/** Per-frame state from the page: Orb, controller, animations, tracked elements. */
const probe = (track) => {
  const m = window.__vxMotion;
  const eff = (el, pseudo) => {
    if (!el || !el.isConnected) return null;
    let o = pseudo ? Number(getComputedStyle(el, pseudo).opacity) : 1;
    for (let e = el; e && e.nodeType === 1; e = e.parentElement) {
      const cs = getComputedStyle(e);
      if (cs.display === "none" || cs.visibility === "hidden") return 0;
      o *= Number(cs.opacity);
    }
    const cs = getComputedStyle(el, pseudo);
    const r = el.getBoundingClientRect();
    return { opacity: Math.round(o * 1000) / 1000, translate: cs.translate, scale: cs.scale, rotate: cs.rotate, clip: cs.clipPath, filter: cs.filter, box: [r.left, r.top, r.width, r.height].map((v) => Math.round(v * 10) / 10) };
  };
  const els = {};
  for (const [k, sel] of Object.entries(track)) {
    // "selector::before" follows a pseudo-element layer (the scrims)
    const [base, pseudo] = sel.split(/(?=::before$)/);
    els[k] = eff(document.querySelector(base), pseudo);
  }
  return {
    now: performance.now(),
    orb: m.orb(),
    snapshot: m.snapshot(),
    animations: m.animations(),
    live: m.live(),
    loops: m.loops(),
    tracked: m.tracked ? m.tracked() : null,
    gum: window.__vxGum ?? null,
    // the few animations still running, named (for the leak check at the end of a sequence)
    running:
      typeof document.getAnimations === "function" && document.getAnimations().length <= 4
        ? document.getAnimations().map((a) => {
            const t = a.effect?.target;
            const timing = a.effect?.getComputedTiming?.() ?? {};
            return { name: a.animationName ?? a.constructor.name, target: t ? `${t.tagName.toLowerCase()}.${String(t.getAttribute("class") ?? "").split(" ")[0]}${a.effect.pseudoElement ?? ""}` : null, state: a.playState, end: timing.endTime, iterations: timing.iterations };
          })
        : null,
    view: document.querySelector(".vx-viewport")?.getAttribute("data-view") ?? null,
    els,
  };
};

(async () => {
  fs.mkdirSync(outDir, { recursive: true });
  for (const f of fs.readdirSync(outDir)) if (/^f\d{4}\.png$/.test(f)) fs.unlinkSync(path.join(outDir, f));
  await new Promise((r) => server.listen(0, "127.0.0.1", r));
  const base = `http://127.0.0.1:${server.address().port}`;
  const browser = await chromium.launch({ args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--font-render-hinting=none"] });
  const context = await browser.newContext({
    viewport: { width: W, height: H },
    deviceScaleFactor: DPR,
    timezoneId: fixture.timezone,
    locale: LANG === "ar" ? "ar" : "en-US",
    colorScheme: "dark",
    reducedMotion: REDUCED ? "reduce" : "no-preference",
  });
  const fake = SEQ !== "timing";
  if (fake) {
    const t0 = new Date(fixture.clock);
    await context.clock.install({ time: new Date(t0.getTime() - 1000) });
    await context.clock.pauseAt(t0);
  }
  await context.addInitScript(([lang, tier]) => {
    localStorage.setItem("vector.lang", lang);
    localStorage.setItem("vector.coreTier", tier);
    // Counts camera/microphone requests: no motion sequence may ever make one (privacy rule).
    window.__vxGum = 0;
    const md = navigator.mediaDevices;
    if (md && typeof md.getUserMedia === "function") {
      const real = md.getUserMedia.bind(md);
      md.getUserMedia = (c) => {
        window.__vxGum += 1;
        return real(c);
      };
    }
  }, [LANG, TIER]);
  await context.route("**/api/v1/**", async (route) => {
    const p = new URL(route.request().url()).pathname.replace(/^\/api\/v1/, "");
    if (route.request().method() === "POST") return route.fulfill({ json: { status: "approved" } });
    if (p in routes) return route.fulfill({ json: routes[p] });
    return route.fulfill({ status: 404, json: { detail: "not in QA fixture" } });
  });
  await context.routeWebSocket(/\/api\/v1\/events/, (ws) => {
    ws.onMessage(() => undefined);
    for (const e of fixture.events) ws.send(JSON.stringify(e));
  });
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => m.type() === "error" && !/GPU stall|ReadPixels/.test(m.text()) && errors.push(m.text()));
  await page.goto(`${base}/${fake ? "?motionqa" : ""}#token=${fixture.token}`);
  await page.waitForSelector(".vx-home .vx-orb-hit", { timeout: 30000 });
  await page.waitForFunction(() => document.querySelector(".vx-orb-layer")?.getAttribute("data-orb-ready") === "true", null, { timeout: 30000 });
  await page.evaluate(() => Promise.all(["300 28px Roboto", "400 14px Roboto", "400 14px Inter"].map((f) => document.fonts.load(f))).then(() => document.fonts.ready));
  await page.waitForTimeout(400);

  const frames = [];
  let n = 0;
  const step = 1000 / FPS;
  // React schedules its renders on a MessageChannel, which runs in real time, not on the fake clock: after an
  // input or a timer, let that work finish (message round-trips until the DOM stops changing) before the
  // screenshot, so the image and the probe that follows it see the same committed state.
  const flush = () =>
    page.evaluate(async () => {
      const tick = () =>
        new Promise((r) => {
          const c = new MessageChannel();
          c.port1.onmessage = () => r();
          c.port2.postMessage(0);
        });
      let changed = true;
      const mo = new MutationObserver(() => {
        changed = true;
      });
      mo.observe(document.documentElement, { subtree: true, childList: true, attributes: true, characterData: true });
      for (let k = 0; k < 60 && changed; k++) {
        changed = false;
        await tick();
        await tick();
      }
      mo.disconnect();
    });
  const shot = async (label) => {
    const file = path.join(outDir, `f${String(n).padStart(4, "0")}.png`);
    if (fake) {
      await flush();
      await page.evaluate(() => window.__vxMotion.sync?.());
    }
    await page.screenshot({ path: file });
    const meta = await page.evaluate(probe, TRACK);
    frames.push({ i: n, file: path.basename(file), label, ...meta });
    n += 1;
  };
  /** Captures `ms` of the sequence at FPS, starting with the current frame. */
  const record = async (ms, label) => {
    const count = Math.round((ms / 1000) * FPS);
    for (let k = 0; k < count; k++) {
      await shot(label);
      await page.clock.runFor(step);
    }
  };
  const settle = async (ms) => {
    // advance without capturing (fake time), letting real-time work (fetches, React commits) land
    for (let t = 0; t < ms; t += 100) {
      await page.clock.runFor(100);
      await page.waitForTimeout(5);
    }
  };
  const openWorkspaces = async () => {
    await page.keyboard.press("Control+k");
    await page.waitForSelector("[data-testid=core-load]", { timeout: 30000 });
    await settle(2600);
  };

  let timing = null;
  switch (SEQ) {
    case "idle":
      await record(SECONDS * 1000, "idle");
      break;
    case "states": {
      await settle(1500);
      const per = (SECONDS * 1000) / 6;
      for (const state of ["idle", "thinking", "responding", "alert", "error", "idle"]) {
        await page.evaluate((s) => window.__vxMotion.emit({ type: "activity", state: s }), state);
        await record(per, state);
      }
      break;
    }
    case "wake":
      await settle(2000);
      await shot("home");
      await page.keyboard.press("Control+k");
      await record(2400, "wake");
      break;
    case "home":
      await openWorkspaces();
      await shot("workspaces");
      await page.keyboard.press("Escape");
      await record(1800, "home");
      break;
    case "workspace":
      await openWorkspaces();
      await shot("dashboard");
      await page.click(".vx-rail-item:nth-of-type(2)");
      await record(1500, "open");
      await page.keyboard.press("Escape");
      await record(1000, "close");
      break;
    case "command":
      await openWorkspaces();
      await page.click(".vx-command input");
      await page.keyboard.type("Vector, open Research");
      await settle(200);
      await shot("typed");
      await page.keyboard.press("Enter");
      await record(1500, "open");
      await page.keyboard.press("Escape");
      await record(1000, "close");
      break;
    case "drawer":
      await openWorkspaces();
      await shot("dashboard");
      await page.click("[data-testid=system-panel] .vx-more");
      await record(900, "open");
      await page.keyboard.press("Escape");
      await record(700, "close");
      break;
    case "press": {
      await openWorkspaces();
      const b = await page.locator(TRACK.pressed).boundingBox();
      await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2);
      await settle(300);
      await shot("hover");
      await page.mouse.down();
      await record(300, "down");
      await page.mouse.up();
      // the release springs back, and the workspace it opens enters: record until both have settled
      await record(1500, "up");
      break;
    }
    case "nav":
      // the rail's active light travels to each new selection (an open window covers the rail, so the
      // selection changes from the dashboard, as a user does it)
      await openWorkspaces();
      await shot("dashboard");
      await page.click(".vx-rail-item:nth-of-type(2)");
      await record(900, "research");
      await page.keyboard.press("Escape");
      await record(900, "dashboard");
      await page.click(".vx-rail-item:nth-of-type(3)");
      // the window's frame finishes drawing at about 940 ms; record past it so the end state is settled
      await record(1300, "agents");
      break;
    case "timing": {
      // Real time: the Orb at rest, then a wake sequence, measured from requestAnimationFrame in the page.
      const cdp = CPU > 1 ? await context.newCDPSession(page) : null;
      if (cdp) await cdp.send("Emulation.setCPUThrottlingRate", { rate: CPU });
      await page.waitForTimeout(2500);
      const measure = (ms) => page.evaluate((d) => new Promise((resolve) => {
        const t = [];
        const end = performance.now() + d;
        const f = (now) => {
          t.push(now);
          if (now < end) requestAnimationFrame(f);
          else resolve(t);
        };
        requestAnimationFrame(f);
      }), ms);
      await page.evaluate(() => window.__vxMotion.resetFrames());
      const restRaf = await measure(5000);
      const restOrb = await page.evaluate(() => window.__vxMotion.frames());
      await page.evaluate(() => window.__vxMotion.resetFrames());
      const wakeP = measure(2500);
      await page.keyboard.press("Control+k");
      const wakeRaf = await wakeP;
      const wakeOrb = await page.evaluate(() => window.__vxMotion.frames());
      await page.waitForTimeout(1500);
      const homeP = measure(2000);
      await page.keyboard.press("Escape");
      const homeRaf = await homeP;
      const after = await page.evaluate(() => ({ snapshot: window.__vxMotion.snapshot(), animations: window.__vxMotion.animations(), live: window.__vxMotion.live(), loops: window.__vxMotion.loops() }));
      const heap = await page.evaluate(() => (performance.memory ? performance.memory.usedJSHeapSize : null));
      timing = { cpuThrottle: CPU, restRaf, restOrb, wakeRaf, wakeOrb, homeRaf, after, heap, glRenderer: await page.evaluate(() => { const gl = document.createElement("canvas").getContext("webgl"); const ext = gl?.getExtension("WEBGL_debug_renderer_info"); return gl ? String(gl.getParameter(ext ? ext.UNMASKED_RENDERER_WEBGL : gl.RENDERER)) : null; }) };
      break;
    }
  }
  const out = { sequence: SEQ, fps: FPS, size: [W, H], dpr: DPR, lang: LANG, reduced: REDUCED, tier: TIER, fakeClock: fake, frames, timing, errors };
  fs.writeFileSync(path.join(outDir, "frames.json"), JSON.stringify(out, null, 1));
  console.log(JSON.stringify({ outDir, sequence: SEQ, frames: frames.length, errors }));
  await browser.close();
  server.close();
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
