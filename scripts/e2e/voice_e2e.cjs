// Browser end-to-end test of voice against a REAL gateway with the real models
// (scripts/e2e/chat_stack.py --mode mock --voice-models-dir DIR).
//   node scripts/e2e/voice_e2e.cjs <url-file> <speech.wav> <out.json> [screenshot-dir]
// Chromium's fake capture device plays <speech.wav> as the microphone (16-bit PCM WAV), so the whole real
// path runs: permission prompt -> getUserMedia -> capture worklet -> /api/v1/voice -> VAD -> Whisper -> Core
// (mock model: canned text) -> Supertonic 3 M3 -> Web Audio playback. A physical microphone is the one
// thing this cannot exercise.
const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const [urlFile, wav, outFile, shots] = process.argv.slice(2);
const url = fs.readFileSync(urlFile, "utf8").trim();
let failures = 0;
const results = { checks: [] };
const check = (ok, what) => {
  console.log(`${ok ? "PASS" : "FAIL"} ${what}`);
  results.checks.push({ ok, what });
  if (!ok) failures++;
};

// Instruments the page: track stops, played audio buffers and their schedule (for gap measurement).
const INSTRUMENT = () => {
  window.__voice = { trackStops: 0, gum: 0, played: [], speech: 0 };
  const stop = MediaStreamTrack.prototype.stop;
  MediaStreamTrack.prototype.stop = function () {
    window.__voice.trackStops++;
    return stop.call(this);
  };
  const gum = MediaDevices.prototype.getUserMedia;
  MediaDevices.prototype.getUserMedia = function (c) {
    window.__voice.gum++;
    return gum.call(this, c);
  };
  const start = AudioBufferSourceNode.prototype.start;
  AudioBufferSourceNode.prototype.start = function (when) {
    const ctx = this.context;
    window.__voice.played.push({ when, dur: this.buffer ? this.buffer.duration : 0, now: ctx.currentTime, rate: this.buffer?.sampleRate });
    return start.call(this, when);
  };
  window.speechSynthesis && (window.speechSynthesis.speak = () => { window.__voice.speech++; });
};

async function openWorkspace(page) {
  await page.goto(url);
  const open = page.getByRole("button", { name: "Open workspaces" });
  if (await open.count()) await open.click();
  await page.locator(".vx-mic").waitFor();
}

function watchSockets(page, log) {
  page.on("websocket", (ws) => {
    if (!ws.url().endsWith("/api/v1/voice")) return;
    log.opened++;
    ws.on("framesent", (f) => (typeof f.payload === "string" ? log.sentText.push(JSON.parse(f.payload).type) : log.sentAudio++));
    ws.on("framereceived", (f) => {
      if (typeof f.payload === "string") {
        const ev = JSON.parse(f.payload);
        if (ev.type !== "chat.delta") log.events.push({ t: Date.now(), ...ev });
      } else log.audioBytes += f.payload.length;
    });
    ws.on("close", () => log.closed++);
  });
}

(async () => {
  // full Chromium (new headless): the real permission model (headless shell refuses capture outright)
  const browser = await chromium.launch({
    channel: "chromium",
    args: ["--use-fake-device-for-media-stream", `--use-file-for-fake-audio-capture=${path.resolve(wav)}`, "--autoplay-policy=no-user-gesture-required"],
  });

  // 1. Permission denied: nothing is captured, nothing is sent, the indicator stays off.
  {
    const ctx = await browser.newContext({ viewport: { width: 1600, height: 900 } });
    const page = await ctx.newPage();
    const log = { opened: 0, closed: 0, sentText: [], sentAudio: 0, events: [], audioBytes: 0 };
    watchSockets(page, log);
    await page.addInitScript(INSTRUMENT);
    await openWorkspace(page);
    const mic = page.locator(".vx-mic");
    await page.waitForFunction(() => !document.querySelector(".vx-mic").disabled, null, { timeout: 20000 });
    check((await page.evaluate(() => window.__voice.gum)) === 0, "deny: the microphone is not requested before the click");
    await mic.click();
    await page.getByTestId("voice-status").waitFor({ timeout: 10000 });
    const note = await page.getByTestId("voice-status").textContent();
    check(/denied/i.test(note), `deny: the refusal is shown ("${note}")`);
    check((await mic.getAttribute("data-live")) === null, "deny: the mic button is not lit");
    check(log.opened === 0, "deny: no voice connection is opened");
    await ctx.close();
  }

  // 2. Permission granted: one real voice turn from the fake microphone to M3 playback.
  const ctx = await browser.newContext({ viewport: { width: 1600, height: 900 } });
  await ctx.grantPermissions(["microphone"]);
  const page = await ctx.newPage();
  const log = { opened: 0, closed: 0, sentText: [], sentAudio: 0, events: [], audioBytes: 0 };
  watchSockets(page, log);
  await page.addInitScript(INSTRUMENT);
  await openWorkspace(page);
  const mic = page.locator(".vx-mic");
  await page.waitForFunction(() => !document.querySelector(".vx-mic").disabled, null, { timeout: 20000 });
  const t0 = Date.now();
  await mic.click();
  await page.waitForFunction(() => document.querySelector(".vx-mic").dataset.live === "listening", null, { timeout: 10000 });
  check(true, "grant: the mic button lights as soon as the microphone is live");
  check(await page.locator(".vx-mic-mute").isVisible(), "grant: a mute control is shown while live");
  await page.waitForFunction(() => window.__voice && window.__voice.played.length > 0, null, { timeout: 90000 });
  if (shots) await page.screenshot({ path: path.join(shots, "voice-live.png") });
  // let the reply finish
  const deadline = Date.now() + 60000;
  while (Date.now() < deadline && !log.events.some((e) => e.type === "tts.end")) await page.waitForTimeout(200);
  await page.waitForTimeout(4000);
  const final = log.events.find((e) => e.type === "stt.final");
  const ready = log.events.find((e) => e.type === "ready");
  const vadEnd = log.events.find((e) => e.type === "vad.end");
  const firstChunk = log.events.find((e) => e.type === "tts.chunk");
  const played = await page.evaluate(() => window.__voice.played);
  check(log.sentText[0] === "session.start", "grant: the session starts with explicit consent");
  check(!!ready && ready.voice === "supertonic-3/M3", "grant: the gateway answers with the selected voice (supertonic-3/M3)");
  check(log.sentAudio > 0, `grant: microphone audio frames were streamed (${log.sentAudio} messages)`);
  check(!!final && final.text.length > 10, `grant: speech was recognised: "${final && final.text}"`);
  const outcome = log.events.find((e) => /^chat\.(complete|clarification|blocked|incomplete|failed)$/.test(e.type) && e.source === "voice");
  check(!!outcome, `grant: the turn went through Core (${outcome && outcome.type})`);
  check(played.length > 0 && log.audioBytes > 0, `grant: M3 audio was received (${log.audioBytes} bytes) and scheduled for playback (${played.length} buffers)`);
  check((await page.evaluate(() => window.__voice.speech)) === 0, "grant: browser speech synthesis was never used");
  // playback stability: gaps between consecutive buffers of one reply
  const gaps = [];
  for (let i = 1; i < played.length; i++) gaps.push(+(played[i].when - (played[i - 1].when + played[i - 1].dur)).toFixed(3));
  const underruns = played.filter((p, i) => i > 0 && p.now > played[i - 1].when + played[i - 1].dur).length;
  check(underruns === 0, `grant: no playback underruns (${underruns}); gaps between buffers ${JSON.stringify(gaps)} s`);

  // 3. Mute: audio stops flowing while the session stays.
  await page.locator(".vx-mic-mute").click();
  await page.waitForFunction(() => document.querySelector(".vx-mic").dataset.live === "muted");
  const beforeMute = log.sentAudio;
  await page.waitForTimeout(1500);
  check(log.sentAudio === beforeMute, `mute: no audio is sent while muted (${log.sentAudio - beforeMute} frames in 1.5 s)`);
  check(log.sentText.includes("mic.state"), "mute: the gateway is told");

  // 4. Stop with the button: tracks stopped, connection closed, indicator off.
  await mic.click();
  await page.waitForFunction(() => document.querySelector(".vx-mic").dataset.live === undefined);
  await page.waitForTimeout(500);
  check((await page.evaluate(() => window.__voice.trackStops)) >= 1, "stop: the microphone track is stopped");
  check(log.sentText.slice(-2).join(",") === "mic.state,session.stop", "stop: mic off and session stop are sent");
  check(log.closed >= 1, "stop: the voice connection is closed");

  // 5. Esc also switches the microphone off.
  await mic.click();
  await page.waitForFunction(() => document.querySelector(".vx-mic").dataset.live === "listening", null, { timeout: 10000 });
  await page.keyboard.press("Escape");
  await page.waitForFunction(() => document.querySelector(".vx-mic").dataset.live === undefined, null, { timeout: 5000 });
  check(true, "esc: Escape switches the microphone off");

  results.turn = {
    transcript: final && final.text,
    language: final && final.language,
    stt_decode_s: final && final.decode_s,
    speech_end_to_transcript_ms: final && vadEnd ? final.t - vadEnd.t : null,
    speech_end_to_first_audio_ms: firstChunk && vadEnd ? firstChunk.t - vadEnd.t : null,
    click_to_ready_ms: ready ? ready.t - t0 : null,
    audio_bytes: log.audioBytes,
    buffers: played.length,
    gaps_s: gaps,
    underruns,
  };
  results.event_types = [...new Set(log.events.map((e) => e.type))];
  fs.writeFileSync(outFile, JSON.stringify(results, null, 1));
  await browser.close();
  console.log(failures ? `${failures} FAILED` : "ALL PASSED");
  process.exit(failures ? 1 : 0);
})().catch((e) => {
  console.error(e);
  process.exit(2);
});
