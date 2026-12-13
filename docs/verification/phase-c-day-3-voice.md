# Phase C Day 3 verification: voice intelligence foundation

**Base:** `6995ee1` (Phase C Day 2.1 with its CI results).
**Commits:** `77477e5`, `39e39e0`, `541f53a`, `8239428`, `8d7dfd8`, `c86b24f`, `f917e79`, `6c878dd`,
`d59ec38`, `0116fea`, and the commit that adds this document.

**Request:** the owner's "Day 3 voice intelligence foundation":
- the official voice is Supertonic 3, style M3, exclusively;
- STT in Arabic (including Egyptian) and English;
- a configurable wake word, VAD and barge-in;
- one pipeline through the existing Core (Listen → Transcribe → Understand → Reason → Execute authorized
  actions → Respond → Speak);
- the privacy rules;
- no change to the Orb, the HUD design or the visual identity;
- real audio tested wherever the environment allows, and blockers documented instead of lowering the
  criteria.

**How everything below was produced:**
- All numbers come from the development container: 4 vCPU, 15 GB RAM, no GPU, no sound card and no
  physical microphone. **Nothing was measured on the reference Chromebook.**
- The language model is the mock provider (`scripts/e2e/chat_stack.py --mode mock`). It streams canned
  text at 0.25 s per token, so "Core" times below are the mock's delay, not a real model's.
- Speech, VAD, wake and synthesis use the real pinned weights. No paid service, no cloud audio and no API
  key were used.
- Raw measurement files are in the session scratchpad and are not committed. The Egyptian evaluation clips
  are unlicensed: they were used for local measurement only and are never committed or redistributed.

## Results at a glance

| Acceptance criterion | Result | Evidence |
|---|---|---|
| Real microphone input with permission | **Passes in Chromium with a fake capture device** fed from a WAV. Real permission prompt (deny and grant), real `getUserMedia`, worklet and socket. A physical microphone could not be tested: the container has none. | Browser e2e, 20/20 |
| Real speech recognition | **Passes.** faster-whisper small on the real path, in the browser and over the socket | Browser e2e; WS scenarios |
| Arabic and English evaluated separately | **Done.** English WER 0.064; Modern Standard Arabic WER 0.25 (CER 0.074); Egyptian WER 0.62 (weak) | §STT |
| M3 genuinely integrated | **Passes.** Production adapter loads the pinned Supertonic 3 ONNX modules, style M3 only; no fallback | Real-model tests; A-2 |
| Audio actually played | **Passes in the browser:** M3 PCM is decoded and scheduled by Web Audio, with 0 underruns. Nobody listened to it from the container, which has no speakers. | Browser e2e; WS scenarios |
| Wake word, VAD, interruption tested | **Passes** on real audio | §Wake, §VAD, §Barge-in |
| Privacy verified | **Passes** (S-1 browser flow, S-6 socket guard, audit content) | §Privacy |
| Backend and frontend tests pass | **Pass** locally and in CI | §Tests |
| Docs accurate | This document; `docs/voice-model-integration.md` | — |

Voice gates:
- **A-1** (the owner listens) is pending; it is the owner's decision.
- **A-2** passes in run 1 and **fails in run 2** by one English word.
- **A-3** passes.
- **A-4** passes.
- **P-3** needs the Chromebook.

## Architecture

```
Browser (frontend/src/voice)                   Gateway (backend/src/vector)
 capture.ts  getUserMedia(audio only) ──PCM16 32 ms──► api/voice.py  /api/v1/voice (token, consent gate)
 pcm-worklet.js 48→16 kHz                              │
 client.ts   consent, mute, stop, buffering            ▼
 player.ts   gapless Web Audio  ◄──tts.chunk + PCM──  voice/session.py  VoiceSession (one per socket)
 Shell.tsx   mic button lit while live, mute             ├─ vad.py       Silero v6.3 (ONNX)
                                                         ├─ endpoint.py  speech start/end, pauses
                                                         ├─ wake.py      phrase spotter (Whisper base)
                                                         ├─ stt.py       faster-whisper small (+ optional Arabic model)
                                                         ├─ core.handle(ChatCommand)  ← the existing Core,
                                                         │      Guardian, router and memory unchanged
                                                         └─ tts.py       Supertonic 3, style M3 only
                                                       voice/service.py  pinned models, lazy load/unload,
                                                                         memory admission, cloud refusal
                                                       voice/ports.py    Recognizer / Synthesizer / VAD /
                                                                         WakeSpotter protocols
```

- **One brain.** A spoken turn becomes a `ChatCommand` to `core.handle`, the same entry point as typed chat.
  Voice has no reasoning, intent or action code of its own. Guardian classifies a spoken request exactly as
  a typed one, and an approval still needs the on-screen flow (gate S-2).
- **Ports for local, cloud and hybrid.** The session depends only on the protocols in `ports.py`. Every
  adapter today is local. A cloud adapter would plug in behind `voice_allow_cloud_audio`, which defaults to
  false; the service refuses cloud adapters unless it is set.
- **Layering.** import-linter enforces api → voice → core, so voice cannot reach into the API and Core does
  not know about voice.
- **Optional install.** The `voice` extra adds faster-whisper (CTranslate2), onnxruntime and `av<19`.
  `scripts/voice/fetch_voice_models.py` fetches and verifies the weights by SHA-256; none are committed.

## Implementation summary

| Area | What was built |
|---|---|
| Backend package | `vector/voice/`: 11 modules, about 1,940 lines |
| API | `GET /api/v1/voice/status` (token; loads nothing) and the `/api/v1/voice` WebSocket (token subprotocol, `consent.microphone` required, frame validation) |
| Frontend | `frontend/src/voice/` (capture, worklet, client, player, hook). The existing disabled mic button in `Shell.tsx` is enabled. A mute control appears only while voice is live, and the muted state keeps a dimmer ring. These are the only interface additions; the privacy rules require them. The Orb, its renderer, the motion system, the layout and the design tokens are untouched (`git diff 6995ee1 -- frontend/src/orb frontend/src/motion` is empty). |
| Models | `voice/models.json` is the runtime manifest; `scripts/voice/voice-models.lock.json` pins revisions and hashes, with roles and rejected candidates |
| Tools | `scripts/voice/voice_ws_check.py` (real-audio socket scenarios), `eval_stt.py` (WER/CER, noise, guards), `asr_roundtrip.py` (A-2), `scripts/e2e/voice_e2e.cjs` (browser) |

### Decisions, with evidence

| Decision | Why |
|---|---|
| Supertonic 3 M3 is the only voice. Any failure is reported (`voice.error`), never substituted. | The owner's directive. Browser speech synthesis is never called (e2e check and a source test). |
| STT: faster-whisper **small** int8 is the main recognizer | Best accuracy that runs faster than real time on 2 threads (RTF 0.19–0.24). |
| large-v3-turbo is an optional Arabic recognizer, off by default | It is much better on Arabic (MSA WER 0.096, Egyptian 0.41), but costs about 1.8 GB of extra RSS and RTF ≈ 0.87. That does not fit the Chromebook budget by default. |
| Two Egyptian fine-tunes were rejected | moeshawky small-egyptian gave transcripts identical to small on 100/100 FLEURS clips, and 0.631 vs 0.653 on 20 Egyptian clips. nabbra medium-egyptian scored 0.488 at RTF 1.07, worse than turbo and slower than real time. |
| Whisper **base** is the wake spotter and partials model | Spotting accuracy close to small at 2.6× the speed (median 1.47 s vs 3.86 s). openWakeWord was rejected for its CC BY-NC-SA models. |
| Decode guards | One 16 s Egyptian clip looped for 58.7 s. The guards cap decoding at 12 tokens per audio second + 16 (above the 10.2 tokens/s maximum seen in the references). Worst case 8.6 s; p90 RTF 1.79 → 0.30; FLEURS English unchanged; FLEURS Arabic WER 0.251 → 0.266. |
| One encoder pass per utterance | faster-whisper ran the 30 s encoder twice (language detection, then transcription). Reusing the output for identical features saves 1.2–1.5 s per utterance with identical transcripts (5 clips). Speech end → transcript went from 3.2–4.6 s to 2.1–3.1 s for long sentences. |
| TTS threads: 2 | 4 threads were not faster (first audio 0.59 s vs 0.48 s). |

### Bugs found by real-audio testing, and fixed

| Bug | Fix | Commit |
|---|---|---|
| The first words were lost while the models loaded | The client buffers up to 15 s before `session.start` is acknowledged, and drops the buffer on stop | `39e39e0` |
| Teardown left a socket reference after stop | The socket is nulled on teardown | `39e39e0` |
| Wake matching missed real recognizer output: "يافيكتور" fused, "Vic tor" split, "A vector" | Vocative prefix, joined windows, filler words and a length limit; false positives ("a factor of two", "يفكر") stay rejected | `8d7dfd8` |
| Whisper repetition loops (58.7 s decode) | Decode guards | `c86b24f` |
| Two encoder passes per utterance; partials queued ahead of the final on the main model | Encoder reuse; partials on the wake model | `f917e79` |
| **Pre-existing:** the gateway hung on shutdown after any browser session. `/api/v1/events` handlers blocked on the event bus and never noticed the client leaving. | The handler also waits for the client's disconnect. An ASGI-level test fails on the old code and passes on the new. | `6c878dd` |
| `speak.text` synthesised every sentence before sending any (first audio ≈ 5 s), and mixed replies were labelled with one language | One queue item per sentence, and each chunk carries its own sentence's language. First audio 0.6 s. | `d59ec38` |

## STT accuracy

FLEURS test sets (read speech; en_us, ar_eg) and 40 Egyptian conversational clips (16.9 min). Beam 1,
4 threads unless noted. WER is corpus-level.

| Model | Set | n | WER | CER | RTF | Language ID |
|---|---|---|---|---|---|---|
| small | FLEURS en | 50 | **0.064** | 0.030 | 0.19 | 1.00 |
| small | FLEURS ar (MSA) | 50 | **0.251** | 0.074 | 0.22 | 1.00 |
| small | Egyptian | 40 | **0.617** | 0.306 | 0.49 | 1.00 |
| small + guards | FLEURS en / ar | 50 | 0.064 / 0.266 | — | 0.20 | 1.00 |
| small + guards | Egyptian | 40 | 0.631 | 0.321 | 0.24 | 1.00 |
| large-v3-turbo (optional) | FLEURS en / ar | 50 | 0.046 / 0.096 | 0.024 / 0.028 | 0.87 | 1.00 |
| large-v3-turbo (optional) | Egyptian | 20 | 0.409 | 0.213 | 0.40 | 0.95 |

**Noise robustness** (small + guards, 2 threads; babble mixed from other FLEURS speakers; the same 30 clips):

| Set | Clean | Babble 10 dB SNR | Babble 5 dB SNR |
|---|---|---|---|
| English WER | ≈0.08 | 0.198 | 0.241 |
| Arabic WER | ≈0.25 | 0.358 | 0.529 |

Language ID stays at 1.00 in noise. The browser's noise suppression and AGC are on during capture but are not
part of these numbers.

Other points:
- **Punctuation.** Whisper writes punctuation natively, in English and Arabic ("؟", "،").
- **Streaming.** Partial transcripts every 1.2 s while speaking. The final transcript is a full decode
  after the end of speech, because Whisper is not a streaming model.
- **Short Arabic commands are weak on small:**
  - "يا فيكتور افتح التقويم" came out as "يافيكتور افتحة تكويم";
  - "فيكتور كم الساعة" came out as "فيكتور 5 ساعة".

  The optional turbo recognizer is the measured remedy.

## Speech synthesis (M3)

Production adapter, 2 threads, 8 flow steps, speed 1.0 (`bench_idle.json`):

| Text | First audio | RTF | RSS |
|---|---|---|---|
| English, 6.9 s of audio | 0.48 s | 0.254 | 492 MB |
| Arabic, 7.9 s | 0.48 s | 0.237 | 509 MB |
| Egyptian-spelled sentence, 4.4 s | 0.95 s | 0.217 | 511 MB |
| "Done." 1.3 s | 0.51 s | 0.389 | 511 MB |

- Model load: 0.72 s.
- Speed is adjustable from 0.7 to 2.0. The speaker is the same across languages (one style, M3).
- **Streaming over the socket** (`speak.text`, after `d59ec38`):

  | Reply | First audio | Audio length | Underruns |
  |---|---|---|---|
  | Six English sentences | 0.63 s | 16.5 s | 0 |
  | Six Arabic sentences | 0.60 s | 21.5 s | 0 |
  | Mixed reply (Arabic, English, Arabic) | 0.64 s | 7.4 s | 0 |

  Every chunk arrived well before it was needed.
- **Mixed-language check.** large-v3-turbo decoded each segment of the mixed reply on its own:

  | Segment | Language (probability) | Decoded text |
  |---|---|---|
  | 1 | ar (1.0) | "تمام التقرير جاهز." |
  | 2 | en (1.0) | "The summary is on your screen." |
  | 3 | ar (1.0) | "هل تريد أن أرصر صليل الفريق؟" |

  The last sentence was written "أرسله إلى". Both ASR models mishear it, so M3's Arabic articulation of
  that phrase is unclear.

**Gate A-2 (intelligibility round-trip)** on the production adapter, two independent syntheses (the samples
differ), scored by `asr_roundtrip.py` (small, beam 5, language forced):

| Run | English WER (3 texts) | Arabic CER mean (3 texts) | Pass |
|---|---|---|---|
| 1 | 0.000, 0.000, 0.000 | 0.015 | yes |
| 2 | 0.000, **0.045**, 0.000 | 0.015 | **no** |

- In run 2, "revisit" was heard as "we visit". large-v3-turbo hears the same, so the word was really
  blurred in that sample. It is not an ASR slip.
- A-2 fails as defined (English WER 0 in both runs). It is reported, not re-rolled.
- No clipping in any sample. F0 medians: 100–119 Hz.

**Dialect limitation:** M3 reads Arabic as written. It has no Egyptian dialect model, so Egyptian-spelled
text is spoken with standard pronunciation.

## Wake word

Configurable phrases (`voice_wake_phrases`, default `vector` and `فيكتور`). Spotting runs locally on Whisper
base, on segments the VAD has already closed. It runs only while the owner has turned the microphone on
(below).

Test set:
- 70 positives from 11 synthetic speakers who are not M3 (Piper, Kokoro);
- 320 negatives of real human speech from FLEURS (61 minutes);
- babble mixed at 10 and 5 dB.

| Matcher, model | English clean | Arabic clean | Babble 10 dB (en / ar) | Babble 5 dB (en / ar) | False wakes | Median spot time |
|---|---|---|---|---|---|---|
| v1, base | 41/45 | 15/25 | 39 / 13 | 34 / 13 | 0/320 | — |
| **v2, base (shipped)** | **42/45** | **23/25** | 39 / 19 | 35 / 18 | **0/320** | 1.47 s (RTF 0.17) |
| v2, small | 43/45 | 22/25 | 43 / 21 | 42 / 20 | 0/320 | 3.86 s (RTF 0.40) |

- v2 was designed from base's transcripts, so base's v2 numbers are in-sample. Small's transcripts are a
  partly independent check: 17/25 → 22/25 on Arabic.
- One northern-English Piper voice is consistently heard as "Factor". Accent coverage is a limitation.
- **Live:** in the `wake_mix` scenario an unaddressed human sentence was discarded and never reached Core.
  "Vector, open my calendar" became the turn "open my calendar." (speech end → transcript 2.8 s).

## VAD and endpointing

Silero v6.3, 32 ms frames. On real M3 speech the probability peaks above 0.9 and more than 40 % of frames
are speech; on silence it stays below 0.1 (real-model test).

| Scenario | Expected | Result |
|---|---|---|
| `pause_short`: one sentence with a natural 600 ms pause | One turn | One turn: the full sentence |
| `pause_long`: two sentences 2 s apart | Two turns | Two turns |
| `en1`, an 11 s sentence | Not cut | Full transcript, ending "…that is breathe out" |
| Browser, the same sentence | Not cut | Full transcript |

## Barge-in

| Scenario | Stopped after VAD start | State | Result |
|---|---|---|---|
| `bargein_think`: speaks while Core is answering | 323 ms | thinking | Turn 1 cancelled, turn 2 completed, same session |
| `bargein_speak`: speaks while M3 audio plays | 320 ms | playing | `playback.stop`, turn 2 completed, same session |
| Unit tests | — | — | Barge-in cancels and keeps the session; with barge-in off, speech over the reply is ignored |

The browser's echo cancellation is relied on to keep Vector's own voice from triggering barge-in. That
could not be measured without a speaker and a microphone in the same room.

## End-to-end latency (real models, mock Core)

From the end of the user's speech, over the socket, on 18 turns across 9 scenarios:

| Stage | Short commands | Long sentences |
|---|---|---|
| End of speech → final transcript | 1.97–2.57 s | 2.10–3.12 s |
| Core (mock: canned tokens at 0.25 s) | 2.0–2.8 s | 2.0–2.8 s |
| Core finished → first M3 audio | 0.77–1.05 s | 0.78–1.07 s |
| End of speech → first audio, total | 5.0–6.2 s | 5.3–6.4 s |
| **Voice's own share** (total minus Core) | **2.7–3.4 s** | **3.0–4.2 s** |

The end-of-speech figure includes the 800 ms silence that decides the turn has ended. With a real model,
the first audio would follow its first sentence, not its last token.

## Resources and cost

- **Gateway peak RSS:** 1.58–1.66 GB with small, base, M3 and Silero loaded. M3 alone is about 490–510 MB,
  and small about 555 MB.
- **Optional turbo recognizer:** about 1.8 GB more.
- **Idle:** models load on the first session and unload 300 s after the last one. Loading is refused below
  900 MB free (`insufficient_memory`).
- **CPU:** 0.5–1.6 CPU-seconds per second of scenario audio, which is about 13–32 CPU-seconds per turn.
- **Installed size:** the `voice` extra is about 340 MB; the pinned weights are 1,035 MB.
- **Operating cost:** **$0.** No API, no subscription, no cloud audio.
- **Energy (estimate, not measured):** 13–32 CPU-seconds per turn at an assumed 3–7 W per busy core is
  about 0.01–0.06 Wh per turn. At €0.30/kWh that is under €0.00002 per turn.

## Privacy

| Rule | Verified by |
|---|---|
| Explicit permission | Browser e2e: no `getUserMedia` before the click; denial is shown and leaves the mic unlit with no socket; `session.start` must carry `consent.microphone: true` (WS test) |
| Always indicated | e2e: the mic button lights as soon as the track is live; the mute control is shown while live |
| Never secret | Source test: `getUserMedia` appears only in `capture.ts`, with `video: false`; no device enumeration, no `getDisplayMedia`. The server cannot start capture. Frames are dropped unless the client reports the mic on and unmuted (unit test). Wake mode works only inside a session the owner started. |
| No raw audio stored | Audio is held in memory for one utterance only. Unit test: the audit log holds events and sizes, never audio or transcripts. Nothing is written to disk. |
| No external transmission | **S-6:** with socket connect patched to fail, model loading, synthesis, recognition and wake spotting run with zero connection attempts (real models). Cloud adapters are refused by default. |
| Start, stop, mute | e2e: muted sends 0 frames in 1.5 s; stop ends the track, sends mic off and closes the socket; Esc switches the mic off; leaving the page stops it |
| Authority | Spoken text goes to the same `core.handle` and Guardian path as typed text; voice cannot approve (S-2) |
| Audit (S-7) | `voice.connect`, `voice.session` (with the consent flag), `voice.mic`, `voice.wake_mode`, `voice.barge_in` and `voice.turn` go to Guardian's hash-chained audit log, with sizes and ids only |

## Tests

| Suite | Result |
|---|---|
| Backend, CI run 49109640810 on `d59ec38` | Python 3.12 and 3.13, scientific extras, frontend and security all passed: 949 passed, 112 skipped; coverage 85 % |
| `test_voice.py` | 35 passed |
| `test_voice_models.py` (real weights, local) | 5 passed |
| Voice package coverage with the real-model tests (local) | 91 % (stt 91, tts 93, vad 90, wake 100, session 87, service 94) |
| `test_api.py` events-socket disconnect test | Passes; fails on the code before `6c878dd` |
| Frontend vitest | 140 passed, including `voice.test.tsx` (8) and the motion source test |
| Browser e2e (`voice_e2e.cjs`) on the final backend | 20/20 |

Final local gate run, after all code changes: backend pytest 1,057 passed and 5 skipped (the real-model tests,
run separately above); mypy clean on 290 files; import-linter 24 contracts kept; frontend vitest 140 passed;
`tsc --noEmit` and the production build clean; ruff check and format clean; secret scan 0 findings.

CI run 49110687310 on `c7159d0` (the docs commit) failed one test, `test_roadmap_counts_match_the_registry`: the
roadmap still stated the old maturity counts after the two voice capabilities moved to M2. The local run had
been made before the registry change. The roadmap counts were corrected in the next commit, and the full
suite passed again locally (1,057 passed).

## Commands

```bash
cd backend && uv sync --extra voice
```

```bash
python3 scripts/voice/fetch_voice_models.py --dest /path/to/models
```

```bash
cd backend && VECTOR_VOICE_TEST_MODELS=/path/to/models uv run pytest tests/test_voice.py tests/test_voice_models.py
```

```bash
backend/.venv/bin/python scripts/e2e/chat_stack.py --mode mock --port 8795 --data-dir /tmp/vx --url-file /tmp/url --voice-models-dir /path/to/models
```

```bash
node scripts/e2e/voice_e2e.cjs /tmp/url speech16k.wav result.json
```

```bash
python -I scripts/voice/voice_ws_check.py --url-file /tmp/url --wav scenario.wav --out out.json
```

```bash
python -I scripts/voice/eval_stt.py /path/to/models/Systran__faster-whisper-small DIR --set fleurs-en --n 50 --guard --noise babble:10 --out stt.jsonl
```

## Not done, and limits

- **No physical microphone or speaker.** Capture was tested with Chromium's fake device and playback with
  Web Audio scheduling. Echo cancellation during barge-in is unmeasured.
- **Chromebook not measured** (gate P-3). Every number here is from the development CPU.
- **Egyptian Arabic recognition is weak:** WER 0.63 with small, 0.41 with the optional turbo. Short Arabic
  commands are often misheard on small.
- **M3 speaks Arabic as written.** There is no Egyptian accent, and one phrase ("أرسله إلى") is articulated
  unclearly.
- **A-2 failed in run 2** by one English word. A-1, the owner's listening, is pending.
- **Core latency is the mock's.** A real model changes the total, not voice's own share.
- **Wake positives are synthetic** (11 voices); negatives are real human speech. Accent coverage is limited.
  The spotter is a Whisper-based matcher, not a dedicated keyword model, so it costs about 1.5 s per
  segment.
- **No always-on wake.** The wake word works only while the owner has the microphone on. Nothing listens in
  the background, as the privacy rules require.
- **The final transcript is not streaming.** Whisper decodes after the end of speech; partials are
  previews.
- **The turbo recognizer's RAM** (about 1.8 GB) keeps it off by default.
