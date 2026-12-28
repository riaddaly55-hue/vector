const { chromium } = require("playwright"); const fs = require("fs");
const out = process.env.OUT; fs.mkdirSync(out, { recursive: true });
const hide = (x) => String(x).replace(/token=[^" ]*/g, "token=<hidden>").replace(/token\.[\w-]+/g, "token.<hidden>").slice(0, 400);
const BASE = process.env.BASE || "http://127.0.0.1:8765";
(async () => {
  const link = fs.readFileSync(process.env.LOG, "utf8").match(/https?:\/\/[^\s"]*token=[^\s"]*/)[0].replace(/https?:\/\/[^/]+/, BASE);
  const b = await chromium.launch({ args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream", `--use-file-for-fake-video-capture=${process.env.FILM}`] });
  const W = +(process.env.W || 1280), H = +(process.env.H || 720);
  const ctx = await b.newContext({ viewport: { width: W, height: H }, ...(process.env.VID ? { recordVideo: { dir: out, size: { width: W, height: H } } } : {}) }); const page = await ctx.newPage(); const born = Date.now();
  const ext = [], acts = [], images = [];
  page.on("pageerror", (e) => console.log("pageerror", hide(e)));
  page.on("console", (m) => m.type() === "error" && console.log("console", hide(m.text())));
  page.on("request", (r) => { const u = r.url(); if (!/^(data:|blob:)/.test(u) && !u.startsWith(BASE)) ext.push(u); const d = r.postData(); if (d && /gesture_|camera_|consent/.test(d)) acts.push([Date.now(), d]); if (d && /data:image|base64/.test(d)) images.push(u); });
  if (process.env.AR) await page.addInitScript(() => localStorage.setItem("vector.lang", "ar"));
  await page.goto(link); await page.getByRole("button", { name: /Open workspaces|مساحات/ }).first().click();
  await page.waitForFunction(() => !document.querySelector(".vx-command input").disabled, null, { timeout: 30000 });
  const cmd = page.locator(".vx-command input"); await cmd.fill(process.env.Q || "Design a transforming panel enclosure"); await cmd.press("Enter");
  await page.waitForSelector('[data-testid="studio-bom"] tbody tr', { timeout: 90000, state: "attached" });
  await page.waitForTimeout(3000);
  await page.getByTestId("studio-holo").click(); await page.getByTestId("holo-consent").waitFor();
  await page.waitForTimeout(1500); await page.screenshot({ path: `${out}/${process.env.N || "h"}_ask.jpg`, quality: 88 });
  const live0 = await page.evaluate(() => document.querySelector(".vx-holo-video").srcObject);
  console.log("camera before consent", live0);
  const t0 = Date.now(); await page.getByTestId("holo-allow").click();
  await page.getByTestId("holo-meter").waitFor({ timeout: 60000 }); console.log("tracking after", Date.now() - t0, "ms", await page.getByTestId("holo-meter").innerText());
  const secs = +(process.env.SECS || 26), t1 = Date.now(); let k = 0; const rows = [];
  while (Date.now() - t1 < secs * 1000) {
    await page.waitForTimeout(400);
    const r = await page.evaluate(() => { const h = document.querySelector(".vx-holo"); return { vt: document.querySelector(".vx-holo-video").currentTime, mode: h.dataset.mode, st: h.dataset.state, fps: h.dataset.fps, p50: h.dataset.p50, p95: h.dataset.p95, rd: h.dataset.read, dr: h.dataset.drew, lit: [...document.querySelectorAll('.vx-holo-help li[data-lit="true"]')].map((x) => x.textContent).join("+"), part: document.querySelector('[data-testid="holo-part"]')?.textContent }; });
    rows.push(r); console.log(((Date.now() - t1) / 1000).toFixed(1), r.vt.toFixed(1), r.mode, r.fps, r.p50, r.p95, "read", r.rd, "draw", r.dr, "|", r.lit, "|", r.part || "", "|", r.st);
    if (process.env.SHOTS && (Date.now() - t1) / 1000 > k * +process.env.SHOTS) await page.screenshot({ path: `${out}/${process.env.N || "h"}_${String(k++).padStart(2, "0")}.jpg`, quality: 85 });
  }
  const tr = await page.evaluate(() => document.querySelector(".vx-holo").dataset.triangles); console.log("triangles", tr);
  await page.getByTestId("camera-pill").getByRole("button").click(); await page.waitForTimeout(300);
  console.log("after stop", await page.getByTestId("holo-camera").innerText(), await page.evaluate(() => document.querySelector(".vx-holo-video").srcObject));
  console.log("external", ext.length, ext.map(hide).slice(0, 3), "images sent", images.length); for (const [t, d] of acts) console.log(((t - t1) / 1000).toFixed(1), hide(d));
  const vid = page.video(); await ctx.close(); if (vid) { console.log("video starts", (t1 - born) / 1000); await vid.saveAs(out + "/" + (process.env.N || "h") + ".webm"); }
  await b.close();
})().catch((e) => { console.log("FAILED", hide(e)); process.exit(1); });
