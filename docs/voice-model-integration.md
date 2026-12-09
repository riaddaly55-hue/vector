# Voice model integration plan

**Status:** Planned. Nothing here is implemented. The repository has no audio code: no `getUserMedia`,
`AudioContext` or `speechSynthesis` in the frontend, and no voice module in the backend; only the "speech"
role names in `providers/capabilities.py` and `router/types.py`. The voice choice and its evidence are in
`docs/voice-model-research.md`. Registry entries: `voice.layer` (M1) and `voice.conversation` (M1).

## 1. Non-negotiable behaviour

| # | Rule | Enforced by |
|---|---|---|
| V-1 | The active voice is only ever the one the owner **explicitly selected**. Nothing switches it: not an error, not a language, not a missing file, not a model update. | `VoiceService` holds one selection. A test asserts that no other adapter is constructed after a failure. |
| V-2 | **No fallback.** If the selected voice cannot load or synthesise, the response is shown as text and the HUD shows `Voice "<name>" unavailable: <cause>`. Browser `speechSynthesis` is never used. | A typed `VoiceUnavailable` error. The frontend contains no `speechSynthesis` reference, and a lint test greps for it. |
| V-3 | Local and free. There is no network call at synthesis time and no paid API. | The adapter has no HTTP client; a test runs with networking disabled. |
| V-4 | Models are verified before use: size and SHA-256 against `scripts/voice/voice-models.lock.json`. A mismatch is an error (V-2), never a silent re-download. | Hash check on first load, cached by (path, size, mtime) |
| V-5 | Weights never enter Git | `.gitignore` covers the staging directory; the secret and size scan in CI |
| V-6 | No cloning: only built-in voice styles. Reference-audio input is refused (OpenRAIL-M (g)). | The adapter API has no reference-audio parameter |
| V-7 | Spoken content follows the same Guardian and content rules as text. No medical advice (OpenRAIL-M (l)). | Synthesis happens after the response passes the existing pipeline |
| V-8 | The microphone is used only with consent, behind a **visible listening indicator**. It is never activated silently. Voice can never approve R4/R5 actions: those need on-screen confirmation. | See §6 |

## 2. Architecture (fits the modular monolith, ADR-0001)

```
frontend (HUD)                                   backend (FastAPI, loopback only)
┌──────────────────────────┐   /ws/voice (binary  ┌────────────────────────────────────────────┐
│ VoicePlayer (Web Audio)  │◄── PCM chunks, seq) ─┤ vector.voice.api      (router, token auth) │
│  ├ AnalyserNode → level ─┼─► Orb "responding"   │ vector.voice.service  (selection, queue,   │
│  └ queue / barge-in stop │   intensity (spec §8)│                        sentence splitter)  │
│ Settings ▸ Voice         │── select (explicit) ►│ vector.voice.ports    SpeechSynthesizer    │
│  (licence, source, test) │                      │ vector.voice.adapters                      │
│ Mic indicator (§6)       │                      │   supertonic (ONNX Runtime, in-process     │
└──────────────────────────┘                      │     worker)                                │
                                                  │   kokoro, piper (subprocess, by choice)    │
                                                  │   mock (tests, CI)                         │
                                                  └────────────────────────────────────────────┘
```

- **Port.** `SpeechSynthesizer.synthesize(text, lang, style) -> Iterator[AudioChunk]`, with `AudioChunk(pcm16: bytes, sample_rate: int, seq: int)`. Adapters are thin.
- **Supertonic adapter.**
  - It runs the four ONNX modules with ONNX Runtime, which is already maintained upstream.
  - The small MIT pre- and post-processing from the `supertonic` package is reimplemented with attribution: the Unicode indexer, chunking and the flow-matching loop.
  - The archived package is therefore not a runtime dependency. New backend dependency: `onnxruntime`, version pinned, wheel size checked against the Chromebook budget.
- **Kokoro and Piper adapters** run as a **separate process** that speaks a JSON-lines protocol over stdin/stdout. espeak-ng and piper-tts are GPL-3.0, and process isolation keeps them out of the backend process. These adapters exist only if the owner picks option B or C.
- **Import contracts.** A new `vector.voice` package is added to the lint-imports layers. Only `vector.api` may import it, and it may import `vector.kernel`.

## 3. Synthesis pipeline

1. **Sentence splitting.** The assistant's final text is split into sentences, with Arabic and Latin punctuation, never splitting a number or an abbreviation. The first sentence is synthesised immediately; the measured time to first audio is 0.55 s for M3 on the test CPU.
2. **Language per segment.** Arabic-script and Latin-script runs are tagged `ar` and `en`. The same voice style is used for both, so the speaker does not change mid-sentence.
3. **Normalisation.** Numbers, units and abbreviations are expanded per language before synthesis. This is tested with the fixed texts in `scripts/voice/eval-texts.json`.
4. **Streaming.** Each sentence's PCM is sent as a binary WebSocket frame with a sequence number. The HUD queues frames in an `AudioContext` and plays them gaplessly.
5. **Barge-in.** When the user starts speaking, or presses Esc or Stop, the HUD stops playback immediately and sends `cancel`. The service drops queued sentences.
6. **Orb coupling.** An `AnalyserNode` RMS level drives only the motion intensity of the "responding" state (`docs/orb-identity-and-motion-spec.md` §8), never colour or shape.

## 4. Selection, installation and errors

- **Settings ▸ Voice** lists only installed and verified voices. For each it shows the name, engine, languages, licence (with the OpenRAIL-M restrictions for Supertonic), source repository and revision, a "Play sample" button, and **Use this voice**. Selecting a voice needs an on-screen confirmation and writes a Guardian audit entry (`settings.voice.selected`, old → new).
- **First run.** No voice is selected and voice output is off. The HUD offers "Install voice" with the exact command, because the backend does not download models by itself:

  ```bash
  python3 scripts/voice/fetch_voice_models.py --dest /path/on/usb/models/voice
  ```

- **Failure.** Missing file, hash mismatch, out of memory, ONNX error or timeout: the service emits `voice.error {voice, cause, hint}`. The HUD shows a red-text banner (the Orb's colour does not change) and keeps the text reply. The next utterance tries **the same voice** again. There is no automatic switch.

## 5. Resources on the 4 GB Chromebook

- **Lazy load.** The model is loaded on first speech and unloaded after 5 idle minutes (configurable). Its measured RSS is about 490 MB and peak about 560 MB on the test CPU.
- **Admission check.** Before loading, `kernel.hardware` must report available memory of at least the voice's measured peak plus 200 MB. Otherwise the service reports `voice.error cause=insufficient_memory`, with no fallback.
- **CPU.** Two intra-op threads and one synthesis at a time. Synthesis runs at a lower OS priority than the API event loop.
- **Unmeasured on the device.** RTF and time to first audio on the Celeron are unknown (gate P-3). If RTF > 0.8 on the device, the options, in order, are:
  1. fewer flow steps (8 → 5), re-validated by ASR round-trip and listening;
  2. int8 quantisation of `vector_estimator.onnx`, re-validated the same way;
  3. the owner explicitly choosing option C (Piper).

## 6. Microphone, listening and STT (for `voice.conversation`)

- **Indicator and consent.**
  - The microphone opens only after an explicit gesture: a click on the mic button, or a wake word the owner turned on in Settings.
  - While it is open, a **persistent indicator** is shown: a mic glyph and the label "Listening", next to the clock on the home screen. Closing it is always one click or Esc.
  - The browser's own indicator is also present (`permissions-policy: microphone=(self)` is already set in `vector/api/security.py`).
- **Local STT.** The candidate is faster-whisper small int8 (MIT), already used for the round-trip test, or whisper.cpp base. It needs its own CPU and RAM measurement on the device. Silero VAD gates the input.
- **Wake word.** openWakeWord: off by default and local only. Its licence and model must be checked before use.
- **Recordings.** Not stored unless the owner enables it. There is no cloud streaming by default.
- **Authority.** Spoken commands are classified like typed ones. Anything above R1 still needs on-screen Guardian approval.

## 7. Tests (CI uses the mock adapter only)

| Test | What it proves |
|---|---|
| `test_voice_no_fallback` | After the selected adapter raises an error, no other adapter is constructed, the error event carries the cause, and the text reply is still delivered |
| `test_voice_selection_explicit` | Without a selection, synthesis is refused. Selecting needs confirmation and writes an audit entry. |
| `test_voice_hash_mismatch` | A tampered file gives `VoiceUnavailable(cause="hash_mismatch")` |
| `test_voice_offline` | Synthesis makes no network call (socket guard) |
| `test_sentence_split_ar_en` | Arabic and English splitting and normalisation, including numbers |
| `voice.test.ts` (vitest) | Player queue, barge-in stop, indicator visible while the mic is open, no `speechSynthesis` usage |
| Local only: `scripts/voice/bench_tts.py` + `asr_roundtrip.py` | Real models: RTF, memory, WER/CER. Gate thresholds are in `docs/capability-quality-gates.md`. |

## 8. Activation checklist

The voice becomes active only after all of the following:

1. Gates A-1 (owner listening test), A-2 (intelligibility) and A-3 (latency and memory on the test CPU) pass.
2. P-3 (Chromebook measurement) is either passed or explicitly waived by the owner, with the measured numbers recorded.
3. The owner selects the voice in Settings.
