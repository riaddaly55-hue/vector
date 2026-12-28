// Spoken requests through the real interface: a page of the running HUD with a microphone made of WAV files.
//   node scripts/voice/request_eval.cjs <file with the HUD link> <requests.json> <wav-dir> <out.json> [shots-dir]
// Env: ONLY=en01,ar03 (some of them) · ECHO=0.1 (what the loudspeaker returns to the microphone, share of its
// level) · IDLE_MIN=10 (afterwards VECTOR keeps talking by itself into its own microphone this long and
// nothing may start) · FULL=1 (not the light mode).
// Everything is real but the air: capture worklet, socket, recognition, Core, tools, voice, playback.
const fs = require("fs"), path = require("path");
const { chromium } = require("playwright");
const [linkFile, specFile, wavDir, outFile, shots] = process.argv.slice(2);
const link = fs.readFileSync(linkFile, "utf8").trim().replace(/^https?:\/\/[^/]+/, process.env.BASE || "http://127.0.0.1:8765");
const only = (process.env.ONLY || "").split(",").filter(Boolean), ECHO = Number(process.env.ECHO ?? 0.1);
const spec = JSON.parse(fs.readFileSync(specFile, "utf8")).requests.filter((r) => !only.length || only.includes(r.id));

const PAGE = (echo) => {
  const w = (window.__v = { said: null, played: [], sources: 0 });
  let ctx, mic;
  const make = () => {
    if (ctx) return;
    ctx = new OrigCtx({ sampleRate: 48000 });
    mic = ctx.createMediaStreamDestination();
    const hum = ctx.createConstantSource(); hum.offset.value = 1e-5; hum.connect(mic); hum.start();
  };
  const OrigCtx = window.AudioContext, start = AudioBufferSourceNode.prototype.start, stop = AudioBufferSourceNode.prototype.stop;
  navigator.mediaDevices.getUserMedia = async () => { make(); await ctx.resume(); return mic.stream.clone(); };
  AudioBufferSourceNode.prototype.start = function (when = 0, ...a) {
    if (this.context !== ctx && this.buffer) {
      const at = performance.now() + Math.max(0, when - this.context.currentTime) * 1000;
      w.played.push({ at, s: this.buffer.duration });
      if (ctx && echo > 0) { // the loudspeaker as the microphone hears it: later, quieter, a little dull
        const b = ctx.createBuffer(1, this.buffer.length, this.buffer.sampleRate);
        b.copyToChannel(this.buffer.getChannelData(0), 0);
        const n = ctx.createBufferSource(), g = ctx.createGain(), f = ctx.createBiquadFilter(), d = ctx.createDelay(1);
        n.buffer = b; g.gain.value = echo; f.type = "lowpass"; f.frequency.value = 5000; d.delayTime.value = 0.06;
        n.connect(f).connect(g).connect(d).connect(mic);
        start.call(n, ctx.currentTime + (at - performance.now()) / 1000);
        this.__echo = n;
      }
    }
    return start.call(this, when, ...a);
  };
  AudioBufferSourceNode.prototype.stop = function (...a) { try { if (this.__echo) stop.call(this.__echo); } catch { /* ended */ } return stop.apply(this, a); };
  const send = WebSocket.prototype.send; // its last answer said again, for the self-trigger test
  WebSocket.prototype.send = function (d) { if (this.url.endsWith("/api/v1/voice")) w.socket = this; return send.call(this, d); };
  window.__speak = (text, language) => w.socket?.send(JSON.stringify({ type: "speak.text", text, language }));
  window.__say = async (b64) => {
    const raw = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
    const buf = await ctx.decodeAudioData(raw.buffer), x = buf.getChannelData(0);
    let end = x.length - 1; const loud = 0.02 * x.reduce((m, v) => Math.max(m, Math.abs(v)), 0) + 0.004;
    while (end > 0 && Math.abs(x[end]) < loud) end--;
    const n = ctx.createBufferSource(); n.buffer = buf; n.connect(mic); start.call(n);
    w.said = performance.now() + (end / buf.sampleRate) * 1000; // the end of the last word
    return w.said;
  };
};

const TERMINAL = /^chat\.(complete|failed|blocked|clarification|cancelled|incomplete)$/;
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
(async () => {
  const browser = await chromium.launch({ channel: "chromium", args: ["--autoplay-policy=no-user-gesture-required"] });
  const ctx = await browser.newContext({ viewport: { width: 1366, height: 768 } });
  await ctx.grantPermissions(["microphone"]);
  const page = await ctx.newPage();
  const events = [];
  page.on("websocket", (ws) => {
    if (!ws.url().endsWith("/api/v1/voice")) return;
    ws.on("framesent", (f) => { if (typeof f.payload === "string" && f.payload.includes("ui.unable")) events.push({ t: Date.now(), type: "sent.unable" }); });
    ws.on("framereceived", (f) => { if (typeof f.payload === "string") events.push({ t: Date.now(), ...JSON.parse(f.payload) }); });
  });
  page.on("pageerror", (e) => console.log("PAGE ERROR", e.message.slice(0, 200)));
  await page.addInitScript(`(${PAGE.toString()})(${ECHO})`);
  if (process.env.FULL) await page.addInitScript(() => localStorage.setItem("vector.power", "full"));
  await page.goto(link);
  await page.getByRole("button", { name: /^Talk to/ }).click({ timeout: 30000 });
  while (!events.some((e) => e.type === "ready")) await wait(200);
  await wait(9000); // the first lines are prepared
  if (shots) await page.screenshot({ path: path.join(shots, "listening.png") });
  const rows = [];
  const quiet = () => page.evaluate(() => { const p = window.__v.played.at(-1); return !p || performance.now() > p.at + p.s * 1000 + 400; });
  for (const r of spec) {
    const from = events.length, b64 = fs.readFileSync(path.join(wavDir, `${r.id}.wav`)).toString("base64");
    const mark = await page.evaluate(() => window.__v.played.length);
    const end = await page.evaluate((b) => window.__say(b), b64);
    const mine = () => events.slice(from), limit = Date.now() + 240000;
    let done = false;
    while (Date.now() < limit && !done) {
      await wait(150);
      const ev = mine();
      const command = ev.some((e) => e.type === "ui.command"), finished = ev.some((e) => TERMINAL.test(e.type));
      const unable = ev.some((e) => e.type === "tts.start") || !command || Date.now() - ev.find((e) => e.type === "ui.command").t > 2500;
      const last = ev.filter((e) => TERMINAL.test(e.type)).at(-1), after = !last || ev.some((e) => e.type === "tts.start" && e.t >= last.t - 300) || Date.now() - last.t > 6000;
      const talk = ev.filter((e) => e.type === "tts.start").length <= ev.filter((e) => e.type === "tts.end" || e.type === "playback.stop").length;
      if ((command || finished) && talk && unable && after) { await wait(command ? 900 : 1500); done = await quiet(); }
      const heard = ev.find((e) => e.type === "stt.final" || e.type === "stt.empty");
      if (!command && heard && !ev.some((e) => e.type === "turn.started") && Date.now() - heard.t > 9000) done = await quiet();
    }
    const ev = mine(), x = r.expect;
    const first = await page.evaluate(([m, e]) => { const p = window.__v.played.slice(m).find((q) => q.at > e); return p ? (p.at - e) / 1000 : null; }, [mark, end]);
    const command = ev.find((e) => e.type === "ui.command"), term = ev.find((e) => TERMINAL.test(e.type));
    const tools = [...new Set(ev.flatMap((e) => (e.type === "engine.result" || e.type === "engine.intent" || e.type === "plan.step") && (e.tool_id || e.step?.tool_id) ? [e.tool_id || e.step.tool_id] : []))];
    const reply = ev.filter((e) => e.type === "chat.delta").map((e) => e.text).join(""), said = ev.filter((e) => e.type === "tts.chunk" && e.text).map((e) => e.text).join(" ");
    let ok;
    if (x.command) ok = !!command && !ev.some((e) => e.type === "sent.unable") && new RegExp(`^(${x.command})$`).test(command.command) && Object.entries(x.args || {}).every(([k, v]) => command.args[k] === v);
    else ok = term?.type === "chat.complete" && (!x.tool || tools.some((t) => new RegExp(x.tool).test(t))) && (!x.say || reply.includes(x.say)) && reply.trim().length > 0;
    const row = { id: r.id, ok, asked: r.text, heard: ev.find((e) => e.type === "stt.final")?.text ?? null, command: command?.command, args: command?.args, outcome: term?.type, error: term?.error?.cause ?? term?.error?.message, tools, first_sound_s: first === null ? null : +first.toFixed(2), done_s: +((Date.now() - 0 - (await page.evaluate((e) => Date.now() - (performance.now() - e), end))) / 1000).toFixed(1), said, reply: reply.slice(0, 1500), timing: ev.find((e) => e.type === "voice.timing" || e.timing)?.timing };
    rows.push(row);
    console.log(`${ok ? "OK  " : "MISS"} ${r.id} heard «${row.heard}» ${row.command ?? row.tools.join(",")} ${row.outcome ?? ""} first ${row.first_sound_s} s, all ${row.done_s} s\n       said: ${said.slice(0, 220)}`);
    if (shots) await page.screenshot({ path: path.join(shots, `${r.id}.png`) });
    fs.writeFileSync(outFile, JSON.stringify({ echo: ECHO, rows }, null, 1));
  }
  const s = rows.map((r) => r.first_sound_s).filter((v) => v !== null).sort((a, b) => a - b);
  const out = { echo: ECHO, executed: rows.filter((r) => r.ok).length, of: rows.length, first_sound_s: { median: s[s.length >> 1], p90: s[Math.floor(s.length * 0.9)], max: s.at(-1), n: s.length }, rows };
  if (process.env.IDLE_MIN) {
    const from = events.length, until = Date.now() + Number(process.env.IDLE_MIN) * 60000;
    let n = 0;
    while (Date.now() < until) {
      // VECTOR speaks: its last answer again, over and over, into its own microphone
      const r = rows[n % rows.length];
      await page.evaluate(([t, l]) => window.__speak(t, l), [r.said || r.reply.slice(0, 300) || r.asked, r.id.slice(0, 2)]);
      n++;
      await wait(1500);
      while (!(await quiet())) await wait(300);
      await wait(1500);
    }
    const ev = events.slice(from);
    out.idle = { minutes: Number(process.env.IDLE_MIN), started_by_itself: ev.filter((e) => e.type === "turn.started" || e.type === "ui.command").length, ignored_echoes: ev.filter((e) => e.type === "stt.empty" || e.type === "echo.ignored").length, rounds: n };
  }
  fs.writeFileSync(outFile, JSON.stringify(out, null, 1));
  console.log(`${out.executed}/${out.of} executed; first sound median ${out.first_sound_s.median} s, p90 ${out.first_sound_s.p90} s`);
  await browser.close();
})();
