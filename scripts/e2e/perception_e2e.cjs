// Browser end-to-end test of the Spatial Intelligence workspace against a REAL gateway
// (scripts/e2e/chat_stack.py --mode mock) with Chromium's fake camera.
//
//   node scripts/e2e/perception_e2e.cjs <url-file> <data-dir> <scene.y4m> <gestures.y4m> [out-dir] [--video]
//
// The "camera" is Chromium's --use-file-for-fake-video-capture: a Y4M file made from real photographs
// (COCO val2017 scene + a rendered sign; HaGRID hand photos). The detectors, the gesture classifier, the
// workspace, the gateway and the Core are the real ones; the frames are recorded images, not a physical
// camera, and nothing here measures a physical camera's latency, noise or lighting.
const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const args = process.argv.slice(2);
const [urlFile, dataDir, sceneVideo, gestureVideo, out] = args.filter((a) => !a.startsWith("--"));
const video = args.includes("--video");
const url = fs.readFileSync(urlFile, "utf8").trim();
const token = new URL(url).hash.replace("#token=", "");
if (out) fs.mkdirSync(out, { recursive: true });

let failures = 0;
const results = [];
const check = (ok, what) => {
  console.log(`${ok ? "PASS" : "FAIL"} ${what}`);
  results.push({ ok: !!ok, what });
  if (!ok) failures++;
};
const metrics = {};
const api = (page, p, init) =>
  page.evaluate(
    async ([p, t, init]) => {
      const r = await fetch(p, { ...init, headers: { Authorization: `Bearer ${t}`, "Content-Type": "application/json" } });
      return { status: r.status, body: await r.json().catch(() => null) };
    },
    [p, token, init ?? {}],
  );
const shot = async (page, name) => out && page.screenshot({ path: path.join(out, `${name}.png`) });

// Count getUserMedia calls and keep the streams, so the test can see the tracks' real state.
const INSTRUMENT = () => {
  const md = navigator.mediaDevices;
  const orig = md.getUserMedia.bind(md);
  window.__gum = { calls: [], streams: [] };
  md.getUserMedia = async (c) => {
    window.__gum.calls.push(JSON.parse(JSON.stringify(c)));
    const s = await orig(c);
    window.__gum.streams.push(s);
    return s;
  };
};
const tracks = (page) =>
  page.evaluate(() => window.__gum.streams.flatMap((s) => s.getTracks().map((t) => ({ kind: t.kind, state: t.readyState }))));

async function openDashboard(page) {
  const open = page.getByRole("button", { name: /Open workspaces|فتح مساحات العمل/ });
  if (await open.count()) await open.first().click();
  await page.waitForFunction(() => document.querySelector(".vx-command input") && !document.querySelector(".vx-command input").disabled, null, { timeout: 20000 });
}
async function command(page, text) {
  const bar = page.locator(".vx-command input");
  await bar.fill(text);
  await bar.press("Enter");
}
const indicator = (page) => page.getByTestId("camera-indicator").getAttribute("data-capturing");

async function launch(fakeVideo, name) {
  const browser = await chromium.launch({
    args: ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream", `--use-file-for-fake-video-capture=${fakeVideo}`],
  });
  const ctx = await browser.newContext({
    viewport: { width: 1600, height: 900 },
    deviceScaleFactor: 1,
    ...(video && out ? { recordVideo: { dir: path.join(out, name), size: { width: 1600, height: 900 } } } : {}),
  });
  await ctx.addInitScript(INSTRUMENT);
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  // every request body sent by the page: none may carry an image
  const bodies = [];
  const origin = new URL(url).origin;
  const external = [];
  page.on("request", (r) => {
    const u = r.url();
    if (!u.startsWith(origin) && !u.startsWith("data:") && !u.startsWith("blob:")) external.push(u);
    const b = r.postDataBuffer();
    if (b) bodies.push({ url: r.url(), bytes: b.length, text: b.toString("utf8").slice(0, 400000) });
  });
  const sent = [];
  page.on("websocket", (ws) => ws.on("framesent", (f) => sent.push(typeof f.payload === "string" ? f.payload : `<binary ${f.payload.length}>`)));
  return { browser, ctx, page, errors, bodies, sent, external };
}

const IMAGE_RE = /data:image|base64,|"pixels"|"image"\s*:|\/9j\/|iVBORw0KGgo/;

(async () => {
  // ---------------------------------------------------------------------------- phase 1: scene, Core
  await (async () => {
    if (process.env.ONLY_GESTURES) return;
    const { browser, ctx, page, errors, bodies, sent, external } = await launch(sceneVideo, "scene");
    const scripts = [];
    page.on("request", (r) => r.resourceType() === "script" && scripts.push(r.url()));
    await page.goto(url);
    await page.waitForTimeout(2500);
    check(!scripts.some((s) => /PerceptionWorkspace|vision_bundle/.test(s)), "home loads without perception code");
    check((await page.evaluate(() => window.__gum.calls.length)) === 0, "no camera request on load (off by default)");
    check((await page.getByTestId("camera-pill").count()) === 0, "no camera indicator while the camera is off");
    await shot(page, "00-home-unchanged");

    await openDashboard(page);
    await command(page, "open spatial intelligence");
    const ws = page.getByTestId("perception-workspace");
    await ws.waitFor();
    check(await page.getByTestId("camera-consent").isVisible(), "consent card shown before any capture");
    check((await indicator(page)) === "false", "indicator says off before consent");
    check((await page.evaluate(() => window.__gum.calls.length)) === 0, "opening the workspace does not start the camera");
    await shot(page, "01-consent");

    const t0 = Date.now();
    await page.getByTestId("camera-allow").click();
    await page.waitForFunction(() => document.querySelector('[data-testid="camera-indicator"]')?.dataset.capturing === "true", null, { timeout: 15000 });
    metrics.camera_start_ms = Date.now() - t0;
    const calls = await page.evaluate(() => window.__gum.calls);
    check(calls.length === 1 && calls[0].audio === false && !!calls[0].video, "one getUserMedia call, video only, no audio");
    check(await page.getByTestId("camera-pill").isVisible(), "shell camera pill visible while capturing");

    // models load on demand from the gateway (hash-verified there)
    const t1 = Date.now();
    await page.waitForFunction(() => document.querySelector('[data-testid="observe"]') && !document.querySelector('[data-testid="observe"]').disabled, null, { timeout: 60000 });
    metrics.engine_ready_ms = Date.now() - t1;
    await page.waitForTimeout(4000);
    await shot(page, "02-live-detections");

    // Observe: structured observation → gateway → explanation
    await page.getByTestId("observe").click();
    await page.getByTestId("observation-explanation").waitFor({ timeout: 20000 });
    const explanation = await page.getByTestId("observation-explanation").innerText();
    console.log("  explanation:", explanation.replace(/\n+/g, " | ").slice(0, 500));
    const latest = (await api(page, "/api/v1/perception/latest?lang=en")).body;
    const obs = latest?.scene;
    const labels = (obs?.objects ?? []).map((o) => `${o.label}:${o.score.toFixed(2)}`);
    console.log("  objects:", labels.join(", "));
    metrics.scene_objects = obs?.objects ?? [];
    check(obs?.schema === "perception.scene.v1" && obs?.processing === "local_browser", "observation accepted by the gateway and described as a scene, processed locally");
    metrics.scene_relations = (obs?.relations ?? []).slice(0, 8);
    check((obs?.objects ?? []).length > 0, "objects detected in the camera frame");
    check(/not established|cannot|can't|does not/i.test(explanation), "explanation separates what is not established");
    await shot(page, "03-observation");

    // Read text (OCR, in the page)
    await page.getByTestId("read-text").click();
    await page.getByTestId("ocr-result").waitFor({ timeout: 90000 });
    const ocrText = await page.getByTestId("ocr-result").innerText();
    console.log("  ocr:", ocrText.replace(/\n+/g, " | ").slice(0, 300));
    metrics.ocr_text = ocrText;
    check(/EXIT|exit|Exit/.test(ocrText), "English text read from the frame");
    check(/[؀-ۿ]/.test(ocrText), "Arabic text read from the frame");
    await shot(page, "04-ocr");

    // close the workspace: the camera stops at once
    await page.keyboard.press("Escape");
    await page.waitForTimeout(500);
    check((await page.getByTestId("camera-pill").count()) === 0, "closing the workspace removes the indicator");
    check((await tracks(page)).every((t) => t.state === "ended"), "closing the workspace ends every capture track");

    // Core: "observe my environment" → perception.request → workspace asks → user starts camera → answer
    await command(page, "observe my environment");
    await page.getByTestId("perception-ask").waitFor({ timeout: 15000 });
    check((await indicator(page)) === "false", "a Core request does not start the camera by itself");
    await shot(page, "05-core-ask");
    const t2 = Date.now();
    await page.getByTestId("camera-start").click();
    const dialog = page.getByRole("dialog", { name: "Conversation" });
    await page.waitForFunction(() => !document.querySelector('[data-testid="perception-ask"]'), null, { timeout: 60000 });
    metrics.core_round_trip_ms = Date.now() - t2;
    // the answer is in the conversation
    await page.keyboard.press("Escape").catch(() => undefined);
    await page.waitForTimeout(800);
    const convo = await page.evaluate(async (t) => {
      const r = await fetch("/api/v1/conversations", { headers: { Authorization: `Bearer ${t}` } });
      const list = (await r.json()).items ?? [];
      const c = list[0];
      const m = await fetch(`/api/v1/conversations/${c.id}/messages`, { headers: { Authorization: `Bearer ${t}` } });
      return { id: c.id, messages: (await m.json()).items ?? [] };
    }, token);
    const answer = convo.messages.filter((m) => m.role === "assistant").at(-1);
    console.log("  core answer:", (answer?.content ?? "").replace(/\n+/g, " | ").slice(0, 500));
    check(!!answer && answer.metadata?.status === "completed" && answer.metadata?.kind === "perception.observe", "Core answered the request from the observation");
    check(!!answer && (obs?.objects ?? []).some((o) => answer.content.includes(o.label)), "the answer names objects from the observation");
    check(!!answer && /rules|not a model/i.test(JSON.stringify(answer)), "the answer is labelled as a rules answer, not a model answer");

    // a follow-up question goes to the (mock) model with the observation in the prompt
    if (await dialog.count()) await page.keyboard.press("Escape").catch(() => undefined);
    await openDashboard(page).catch(() => undefined);
    await command(page, "Which of these things is closest to the left edge?");
    await page.waitForTimeout(6000);
    const log = path.join(dataDir, "mock_requests.jsonl");
    const reqs = fs.existsSync(log) ? fs.readFileSync(log, "utf8").trim().split("\n").map((l) => JSON.parse(l)) : [];
    const lastReq = reqs.at(-1);
    const system = lastReq?.messages?.find((m) => m.role === "system")?.content ?? "";
    check(/<visual_observation/.test(system), "the follow-up prompt carries the <visual_observation> block");
    check(!IMAGE_RE.test(JSON.stringify(reqs)), "no image data reaches the model");
    metrics.prompt_block = (system.match(/<visual_observation[\s\S]*?<\/visual_observation>/) ?? [""])[0].slice(0, 1200);

    // stop: Stop button in the shell pill
    await command(page, "open spatial intelligence").catch(() => undefined);
    await page.getByTestId("perception-workspace").waitFor();
    if ((await indicator(page)) !== "true") {
      await page.getByTestId("camera-start").click();
      await page.waitForFunction(() => document.querySelector('[data-testid="camera-indicator"]')?.dataset.capturing === "true", null, { timeout: 15000 });
    }
    const t3 = Date.now();
    await page.getByTestId("camera-stop").click();
    await page.waitForFunction(() => document.querySelector('[data-testid="camera-indicator"]')?.dataset.capturing === "false", null, { timeout: 5000 });
    metrics.stop_ms = Date.now() - t3;
    const tr = await tracks(page);
    check(tr.length > 0 && tr.every((t) => t.state === "ended"), `Stop ends every capture track (${tr.length} tracks across ${(await page.evaluate(() => window.__gum.calls.length))} starts)`);
    check((await page.getByTestId("camera-pill").count()) === 0, "indicator gone after Stop");
    await shot(page, "06-stopped");

    // privacy over the whole session
    const big = bodies.filter((b) => b.bytes > 64 * 1024);
    check(big.length === 0, `no large request bodies (largest ${Math.max(0, ...bodies.map((b) => b.bytes))} bytes)`);
    check(!bodies.some((b) => IMAGE_RE.test(b.text)) && !sent.some((s) => IMAGE_RE.test(s)), "no image data in any request or WebSocket frame");
    metrics.largest_request_bytes = Math.max(0, ...bodies.map((b) => b.bytes));
    const audit = (await api(page, "/api/v1/guardian/audit?limit=200")).body.items.filter((r) => r.action.startsWith("perception."));
    const actions = audit.map((r) => `${r.action}:${r.outcome}`);
    console.log("  audit:", [...new Set(actions)].join(", "));
    check(["perception.consent_granted", "perception.camera_started", "perception.camera_stopped", "perception.observation"].every((a) => actions.some((x) => x.startsWith(a))), "consent, start, stop and observations are in the Guardian audit");
    check(!JSON.stringify(audit).match(IMAGE_RE), "audit records hold no image data");
    metrics.audit_actions = [...new Set(actions)];
    check(external.length === 0, `no request leaves the gateway's origin (${external.slice(0, 3).join(", ")})`);
    check(errors.filter((e) => !/XNNPACK|TensorFlow Lite/.test(e)).length === 0, `no page errors or CSP violations (${errors.slice(0, 3).join(" / ")})`);
    await ctx.close();
    await browser.close();
  })();

  // ------------------------------------------------------------------------- phase 2: gestures, model
  await (async () => {
    const { browser, ctx, page, errors, external } = await launch(gestureVideo, "gestures");
    const phaseStart = new Date().toISOString(); // the audit log persists across runs; count only this one
    await page.goto(url);
    await page.waitForTimeout(1500);
    // a Reality scene for the screen-space viewer (Guardian-mediated tool through the API)
    const created = await api(page, "/api/v1/reality/scenes", { method: "POST", body: JSON.stringify({ request: { teeth: [24, 36], module_mm: 2 }, reason: "perception e2e" }) });
    check(created.status === 201, "a gear scene exists for the gesture viewer");
    await openDashboard(page);
    await command(page, "open spatial intelligence");
    await page.getByTestId("perception-workspace").waitFor();
    await page.getByTestId(await page.getByTestId("camera-allow").count() ? "camera-allow" : "camera-start").click();
    await page.waitForFunction(() => document.querySelector('[data-testid="observe"]') && !document.querySelector('[data-testid="observe"]').disabled, null, { timeout: 60000 });
    await page.getByTestId("sp-viewer").waitFor({ timeout: 20000 });
    await page.waitForFunction(() => document.querySelector('[data-testid="sp-viewer"]')?.dataset.azimuth, null, { timeout: 20000 });
    const az0 = Number(await page.getByTestId("sp-viewer").getAttribute("data-azimuth"));
    const panel = page.getByTestId("gesture-panel");
    check((await panel.getAttribute("data-mode")) === "off", "gestures are off by default");
    // seconds of footage with gestures off: no action may happen
    await page.waitForTimeout(6000);
    check(Number(await page.getByTestId("sp-viewer").getAttribute("data-azimuth")) === az0, "with gestures off, hands in view do not move the model");
    await page.getByTestId("gesture-toggle").click();
    check((await panel.getAttribute("data-mode")) === "armed", "enabling gestures arms them (no action until an open palm is held)");
    const tA = Date.now();
    const sampler = setInterval(async () => {
      const t = await page.getByTestId("gesture-panel").innerText().catch(() => "");
      if (process.env.DEBUG_GESTURES) console.log("   ", ((Date.now() - tA) / 1000).toFixed(1), t.replace(/\n+/g, " | ").slice(0, 200));
    }, 1000);
    await page.waitForFunction(() => document.querySelector('[data-testid="gesture-panel"]')?.dataset.mode === "active", null, { timeout: 30000, polling: 200 });
    metrics.activation_ms = Date.now() - tA;
    clearInterval(sampler);
    await shot(page, "10-gestures-active");
    // the footage loops: open palm → pinch moving right → fist held
    const tR = Date.now();
    await page.waitForFunction((a) => Math.abs(Number(document.querySelector('[data-testid="sp-viewer"]')?.dataset.azimuth) - a) > 5, az0, { timeout: 30000, polling: 200 });
    metrics.rotate_after_active_ms = Date.now() - tR;
    const az1 = Number(await page.getByTestId("sp-viewer").getAttribute("data-azimuth"));
    check(Math.abs(az1 - az0) > 5, `a pinch drag rotated the model (azimuth ${az0.toFixed(1)}° → ${az1.toFixed(1)}°)`);
    await shot(page, "11-gesture-rotated");
    await page.waitForFunction(() => /play_pause|Pause|Play|تشغيل|إيقاف/.test(document.querySelector('[data-testid="gesture-last"]')?.textContent ?? ""), null, { timeout: 30000, polling: 200 }).catch(() => undefined);
    const last = await page.getByTestId("gesture-last").innerText();
    console.log("  last gesture action:", last);
    const audit = (await api(page, "/api/v1/guardian/audit?limit=300")).body.items.filter((r) => r.action === "perception.gesture_action" && r.ts >= phaseStart);
    const acts = audit.map((r) => r.payload?.action ?? r.payload?.detail?.action).filter(Boolean);
    console.log("  gesture actions audited:", acts.join(", "));
    metrics.gesture_actions = acts;
    check(acts.length > 0 && acts.every((a) => ["model.play_pause", "model.reset", "model.select_next", "workspace.open_modeling"].includes(a)), "only allow-listed gesture actions were audited");
    await page.evaluate(() => { const d = document.querySelector('[data-testid="diagnostics"]'); if (d) d.open = true; });
    await page.waitForTimeout(1500);
    const diag = await page.getByTestId("diagnostics").innerText().catch(() => "");
    metrics.diagnostics = diag.replace(/\n+/g, " | ");
    await page.getByTestId("camera-stop").click();
    await page.waitForTimeout(300);
    const tr = await tracks(page);
    check(tr.every((t) => t.state === "ended") && (await panel.getAttribute("data-mode")) === "off", "Stop ends the tracks and switches gestures off");
    check(external.length === 0, `no request leaves the gateway's origin (${external.slice(0, 3).join(", ")})`);
    check(errors.filter((e) => !/XNNPACK|TensorFlow Lite/.test(e)).length === 0, `no page errors or CSP violations (${errors.slice(0, 3).join(" / ")})`);
    await ctx.close();
    await browser.close();
  })();

  if (out) fs.writeFileSync(path.join(out, "perception_e2e.json"), JSON.stringify({ results, metrics }, null, 1));
  console.log(JSON.stringify(metrics, null, 1).slice(0, 4000));
  console.log(failures ? `${failures} FAILED` : "ALL PASSED");
  process.exit(failures ? 1 : 0);
})().catch((e) => {
  console.error(e);
  process.exit(2);
});
