# Voice integration

**Status:** Implemented on Phase C Day 3 (`vector.voice`, `/api/v1/voice`, the HUD microphone
button). Measurements, evidence and limitations are in
`docs/verification/phase-c-day-3-voice.md`. Why this voice was chosen: `docs/voice-model-research.md`.
Registry entries: `voice.layer` and `voice.conversation`.

## 1. Non-negotiable behaviour

| # | Rule | Enforced by |
|---|---|---|
| V-1 | The only voice is **Supertonic 3, style M3**, which the owner selected (reference `supertonic3-M3-en.wav`). Nothing switches it: not an error, a language, a missing file or a model update. | `tts.SELECTED_STYLE = "M3"`. The manifest pins only `voice_styles/M3.json`, and the adapter cannot load another style. |
| V-2 | **No fallback.** If M3 cannot load or synthesise, the reply stays as text and the HUD shows "The voice (Supertonic 3 M3) is unavailable; replies stay text". Browser speech synthesis is never used. | `VoiceUnavailable(component, cause)`. A frontend test fails on any `speechSynthesis` or `SpeechSynthesisUtterance` reference, and the browser e2e checks it at runtime. |
| V-3 | Local and free: no network call when listening or speaking, and no paid API. | Every adapter has `location = "local"`. `_require_local` refuses any other location unless `voice_allow_cloud_audio` is set, and it is false by default. |
| V-4 | Every model file is checked for size and SHA-256 against `vector/voice/models.json` before first use. A mismatch is an error (V-2), never a silent re-download. | `VoiceService.verify`. A test checks that the manifest equals `scripts/voice/voice-models.lock.json`. |
| V-5 | Weights never enter Git | They are fetched into `<data_dir>/models/voice` by `scripts/voice/fetch_voice_models.py` |
| V-6 | No cloning. The adapter has no reference-audio input. | `SupertonicVoice` takes text, language and speed only |
| V-7 | Spoken content is Core's reply, after the same Guardian and content checks as text. | The session speaks only Core events (`chat.delta`, the clarification and blocked text) |
| V-8 | The microphone opens only with explicit consent and a visible indicator, and closes with one click or Esc. Voice cannot approve sensitive actions. | §5 |

## 2. Architecture

```
HUD (browser)                                         gateway (FastAPI, loopback)
┌───────────────────────────────┐  /api/v1/voice     ┌──────────────────────────────────────────┐
│ mic button → startCapture()   │  WS vector.voice.v1│ api/voice.py  token+Host/Origin, schema   │
│   getUserMedia (audio only)   │── JSON control ───►│   consent gate, frame validation          │
│   AudioWorklet → 16 kHz PCM16 │── binary frames ──►│ voice/session.py  VoiceSession            │
│ VoiceClient (state, buffering)│                    │   VAD → endpointer → (wake) → STT         │
│ VoicePlayer (Web Audio, gap-  │◄─ tts.chunk+PCM ───│   → core.handle(ChatCommand) ─► Core      │
│   less queue, stop on barge)  │◄─ events ──────────│   → SentenceStream → Supertonic M3        │
│ indicator: lit mic, mute, note│                    │ voice/service.py  verify, admit, lazy load│
└───────────────────────────────┘                    └──────────────────────────────────────────┘
```

- **One brain.** The session does not reason. Each understood utterance becomes an ordinary `ChatCommand` (`request_id = "voice-…"`) passed to `core.handle`. Routing, Guardian checks, memory, audit and the conversation store are the same as for typed chat, and voice turns appear in the conversation list. Core's events go back to the client marked `source: "voice"`.
- **Ports** (`voice/ports.py`): `VoiceActivityDetector`, `SpeechRecognizer`, `SpeechSynthesizer`. Each carries a `location` (`local`, `cloud` or `hybrid`). A cloud or hybrid adapter can be added later behind the same ports. The service refuses it unless the owner turns on `voice_allow_cloud_audio`.
- **Adapters.**
  - `SileroVad` (ONNX Runtime, one fresh instance per session).
  - `WhisperRecognizer` (faster-whisper / CTranslate2 int8, with an optional separate Arabic model).
  - `SupertonicVoice`: the four ONNX modules, run with ONNX Runtime. The MIT text preprocessing and the flow-matching loop are reimplemented with attribution, so the archived `supertonic` package is not a dependency.
- **Layering.** `vector.voice` sits between `vector.api` and `vector.core` in the import-linter layers. `api` may import `voice`, `voice` may import `core`, and nothing below imports `voice`.
- **Dependencies.** The optional `voice` extra: numpy, onnxruntime, faster-whisper, and av < 19 (PyAV 19.1 breaks faster-whisper 1.2's decoder). It is about 340 MB installed. Without it, `/voice/status` reports `dependency_missing` and the HUD keeps the microphone off.

## 3. Pipeline

1. **Capture.** `capture.ts` is the only `getUserMedia` caller. It requests audio only (`video: false`), with echo cancellation, noise suppression and AGC. An AudioWorklet decimates to 16 kHz and posts 512-sample PCM16 frames (32 ms).
2. **Buffering before ready.** Loading the models takes several seconds on the first session. Frames heard in that time are kept in memory, at most 15 s, and sent after `session.start` and `mic.state`. The first words are therefore not lost. They are dropped on stop.
3. **VAD and endpointing** (`endpoint.py`).
   - Speech starts after 160 ms above 0.5.
   - It ends after 800 ms below 0.35. The end threshold is lower, so a soft word does not end the turn.
   - If the speech before a pause was a short burst (< 700 ms, as in "so…"), 500 ms more silence is needed.
   - 320 ms of pre-roll is kept, so the first syllable is not cut off.
   - Anything under 250 ms of speech (a cough or a click) is discarded. A turn is closed by force after 30 s.
4. **Wake mode (optional).**
   - It is off by default and is turned on per session by the owner (`wake.mode`). It works only while the microphone is on, lit and unmuted.
   - Each closed segment is transcribed locally by Whisper base and fuzzily matched against `voice_wake_phrases` (`vector`, `فيكتور`). The match tolerates spelling variants and checks the first consonant.
   - Speech without the phrase is discarded and never sent to Core. A phrase followed by a command becomes the turn; a bare phrase opens an 8 s window for the command.
   - The camera is never involved.
5. **STT.** faster-whisper small (int8, beam 1, no previous-text conditioning), with language detection restricted to Arabic and English.
   - **One encoder pass per utterance.** faster-whisper's `detect_language` and `transcribe` each run the 30 s encoder. `_EncoderReuse` (`stt.py`) keeps the first window's encoder output and hands it back only for byte-identical features, which saves 1.2–1.5 s per utterance with identical transcripts.
   - **Decode guards.** Temperature 0 only, `no_repeat_ngram_size` 4, and at most 12 tokens per second of audio + 16 (cap 440). Whisper's repetition loops on dialect speech took up to 58.7 s on one 16 s clip; with the guards the worst case is 8.6 s.
   - **Optional Arabic recognizer.** `voice_stt_arabic_model` (for example large-v3-turbo) re-transcribes utterances detected as Arabic. It is off by default, because it costs about 1.8 GB of extra RAM.
   - **Partials.** Partial transcripts are produced every 1.2 s while speaking, on the wake model (base) when one is loaded, so the final transcript never queues behind a partial on the main model.
6. **Core.** The utterance goes to `core.handle` as a `ChatCommand`.
7. **Speaking.**
   - `SentenceStream` cuts Core's streamed text into sentences, using Arabic and Latin punctuation. Text given directly (`speak.text`) is also queued one sentence at a time, so the first sentence plays while the rest are synthesised (first audio 0.6 s for a six-sentence reply).
   - Each sentence is split into Arabic-script and Latin-script runs, and each run is synthesised by M3 in its language. The speaker is the same throughout.
   - The audio is sent as `tts.chunk` (labelled with the language of its own sentence) followed by one binary PCM16 frame at 44.1 kHz. `VoicePlayer` schedules the chunks gaplessly.
   - Speed is adjustable from 0.7 to 2.0 (`voice_tts_speed`, default 1.05). There are 8 flow steps.
8. **Barge-in.**
   - While Vector is thinking or speaking, or while the client reports that playback is still running, 320 ms of speech above 0.6 interrupts it. The session stops playback (`playback.stop`), clears the speech queue and cancels the Core turn.
   - The interrupting sentence is recorded from its first syllable (pre-roll) and becomes the next turn in the same conversation, without restarting the session.
   - Esc, `turn.cancel` and the stop button do the same.

## 4. Models, installation and resources

- **Pinned set `voice-runtime`** (17 files, 1035 MB), from `scripts/voice/voice-models.lock.json`:
  - Supertonic 3 (8 files, M3 style only; OpenRAIL-M weights, MIT code);
  - Silero VAD v6.3 (MIT);
  - faster-whisper small and base (MIT).

  Optional set: `voice-stt-large` (large-v3-turbo, the optional Arabic recognizer). The two Egyptian fine-tunes measured on Day 3 are kept in the lock file as rejected, with their results, and are not in the runtime manifest. Fetch with:

  ```bash
  python3 scripts/voice/fetch_voice_models.py --dest /path/to/data/models/voice
  ```

- **Lazy load and unload.** Models load when the first session starts and unload `voice_idle_unload_s` (300 s) after the last session ends.
- **Admission.** Loading is refused with `insufficient_memory` when less than `voice_min_free_mb` (900 MB) is available.
- **Threads.** Two intra-op threads per model, and one decode at a time per recognizer.
- **The preview profile** (`config/profiles/preview.yaml`) disables voice.

## 5. Privacy and authority

| Requirement | Implementation |
|---|---|
| Explicit permission | The microphone is requested only when the owner clicks the mic button. The browser's own permission prompt applies. `session.start` must carry `consent.microphone: true`, or no audio is accepted. |
| Always indicated | The mic button is lit (`data-live="listening"`) from the moment the track is live until it stops. A mute button and a status note are visible while live, and the browser's own indicator also shows. |
| Never secret | Nothing opens the microphone on load, on wake or from the server. The server cannot start capture. Frames are dropped unless the client reports the mic on and unmuted. No camera is requested (`video: false`), and a test enforces that. |
| No raw audio stored | Audio lives in memory for one utterance and is dropped after transcription. Nothing is written to disk. The audit log records events and sizes, never audio or text. |
| No external transmission | All adapters are local. Cloud adapters are refused unless `voice_allow_cloud_audio` is set (default false). |
| Start, stop, mute | The mic button toggles. The mute button stops sending audio immediately (verified: 0 frames in 1.5 s). Esc and the stop button close the track and the socket. The page closing stops everything. |
| Authority | Spoken requests are ordinary Core requests. Guardian classifies them exactly like typed ones, and anything needing approval still needs the on-screen confirmation. Voice cannot approve. |

### 5.1 Browser voice (Directive #3 step 4) — a labelled exception

Where the server pipeline has no local models (try-it mode in a Codespace), the HUD can use the
browser's own speech APIs instead (`frontend/src/voice/browserSpeech.ts`). The directive allows this
when it is labelled. It differs from the rules above in one way: **in Chrome, the audio of each press
goes to Google's speech service the whole time the button is held** (the words shown while you
hold come back from it); V.E.C.T.O.R.'s Core gets the words only on release. That is why:

- it is off until the owner agrees to a notice that says exactly this (stored in the browser;
  right-click the mic to see it again or turn it off). A test enforces that the recognizer is never
  created before consent, and that this is the only module touching the browser speech APIs;
- it is push-to-talk only: it listens while the mic button (or Space/Enter on it) is held. Nothing
  is sent to the Core until release. Esc, focus leaving the mic, the window losing focus, a hidden
  tab, or browser mode ending mid-press all drop the press without sending it; a key or pointer
  release anywhere ends it;
- it is always shown: the mic is lit, a "● Listening · browser speech" chip shows the words as
  heard, and the Orb shows Listening;
- replies are spoken with `speechSynthesis` only with a voice that runs on the device
  (`localService`). Chrome's "Google …" voices are network voices and would send the reply's text
  away, so they are never used; without a local voice the reply stays text and the HUD says so.
  Replies are spoken only for requests the owner spoke, never for typed ones. Pressing the mic or
  Esc stops a spoken reply;
- AR/EN follows the HUD language (`ar-SA` / `en-US`). A spoken request is an ordinary Core request,
  under the same Guardian rules as a typed one.

Verified here with a stand-in recognizer injected into Chromium, because Google's speech service is
not reachable from this sandbox. The owner's own Chrome performs the real recognition.

## 6. Tests

| Test | What it proves |
|---|---|
| `backend/tests/test_voice.py` (35) | Text cleaning and sentence and language splitting; wake matching (vocative, split name, fillers, near-miss words); decode guards; encoder reuse only for identical input; partials on the wake model; sentence-by-sentence speaking with per-sentence language; the endpointer (pauses, hesitations, discards, forced ends); the session with fakes (turn through Core, barge-in, mute drops frames, wake flow, no text in the audit log); service verification (missing, mismatch, cloud refused, memory); manifest equals lock; settings; WebSocket API (token, consent gate, frame validation, disabled profile). |
| `backend/tests/test_voice_models.py` (5, local) | The real weights. M3 speech in English and Arabic is detected by Silero, recognised by Whisper in the right language, and the wake phrase is spotted. Loading, synthesis, recognition and wake spotting open no socket (gate S-6). Skipped without `VECTOR_VOICE_TEST_MODELS`. |
| `frontend/src/test/voice.test.tsx` (8) | Client consent order, buffering before ready, mute, stop, nothing sent after stop, playback stop, voice-unavailable; mic button states. |
| `frontend/src/test/motion.test.tsx` | `getUserMedia` appears only in `voice/capture.ts`, with `video: false`; no `getDisplayMedia`, device enumeration, browser speech recognition or synthesis. |
| `scripts/e2e/voice_e2e.cjs` | Real Chromium permission flow with a fake capture device fed from a WAV, against the real gateway and models: deny, grant and one full spoken turn, mute, stop, Esc. |
| `scripts/voice/voice_ws_check.py`, `eval_stt.py` | Real-audio scenarios (latency, endpointing, barge-in, playback underruns, RSS and CPU) and STT accuracy on FLEURS and Egyptian speech |

Measurements, decisions and limitations: [`verification/phase-c-day-3-voice.md`](verification/phase-c-day-3-voice.md).
