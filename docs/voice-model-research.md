# Voice model research: free, local, JARVIS-inspired

**Status:** Under Review. Research and measurements are from 2026-12-09. No voice is active in V.E.C.T.O.R.
yet: the repository has no TTS code. The integration plan is in `docs/voice-model-integration.md`.

## 1. Requirements (from the owner's directive, PART 10)

- **Free and local:** no paid API and no subscription.
- **Arabic and English.** It must be CPU-viable on the reference Chromebook (Celeron, 4 GB RAM) and support streaming (sentence by sentence).
- **JARVIS-*inspired*:** a calm, articulate, refined male assistant voice. **Not** an unauthorised clone of the film actor's voice.
- **Explicit choice:** the voice is replaceable only by an explicit choice of the owner. It never switches silently, and there is no fallback to browser speech synthesis or another voice. Errors are reported.
- **Weights stay out of Git.** Download and verify scripts pin the source, revision, licence and hash.

## 2. Ethics decision: `jarvis-high.onnx` is excluded as a default

The owner uploaded `jarvis-high.onnx` (114,199,011 bytes, SHA-256
`9791877d9c099fabbf30be2825e011451c39b3431e21e81e866f5b6507e72993`). It was checked and is **not used as a
voice**:

| Check | Finding |
|---|---|
| Identity of the file | Byte-identical to `en/en_GB/jarvis/high/jarvis-high.onnx` in the Hugging Face repository `jgkawell/jarvis` at revision `37f87631…`: same LFS SHA-256 and size |
| What it is | A Piper (VITS) voice. Its model card says "fine-tuned over 1000 epochs from U.S. lessac (high quality)", en_GB, 22,050 Hz, and the repository describes the voices as ones "that emulate the voice of JARVIS from the Marvel movies". |
| Training data | The repository's `metadata.csv` lists 460 transcribed clips of film dialogue (for example "Though it isn't quite an arc reactor, this power source should suffice."). |
| Conclusion | It is a clone of a real performer's voice made from film recordings, without that performer's consent. The directive forbids "unauthorized cloning of the film actor's exact voice". The MIT tag on the repository covers its authors' files; it cannot grant rights to the performer's voice or the film audio. |

It was measured for engineering comparison only: load time, memory and speed, with `--no-save`. **No audio
from it was kept or delivered**, and it is not in the download manifest.

## 3. Candidates

Licences were read from each model card or LICENSE file at the pinned revision on 2026-12-09.

| Model | Licence (weights / code) | Arabic | English | Size | CPU fit (4 GB Celeron) | Verdict |
|---|---|---|---|---|---|---|
| **Supertonic 3** (Supertone; `supertone-oss-archive/supertonic-3`) | BigScience **OpenRAIL-M** (use restrictions, §6) / MIT | **Yes** (31 languages) | Yes | 400 MB ONNX (4 modules) | Good: measured RTF 0.19–0.23 on 2 threads | **Recommended default** (§5) |
| **Kokoro-82M v1.0** (hexgrad; ONNX export `onnx-community/Kokoro-82M-v1.0-ONNX`) | **Apache-2.0** (weights and model code) | **No** (v1.0 has 8 languages and 54 voices; Arabic is not among them) | Yes, with British male voices | 92 MB int8, 326 MB fp32 | Moderate: measured RTF 0.42–0.53; may not be real time on a Celeron | English alternative |
| **Piper** voices (`rhasspy/piper-voices`) | Per voice (below); the engine is now **GPL-3.0-or-later** (piper1-gpl) | `ar_JO-clartts` (CC-BY-4.0) | Several | 63 MB per medium voice | Excellent: measured RTF 0.05–0.06 | Arabic alternative / low-power fallback **by explicit choice only** |
| Chatterbox Multilingual (Resemble AI) | MIT | Yes (23 languages) | Yes | ~3.2 GB (0.5B LLM backbone + decoder) | No: too large for 4 GB | Rejected (hardware) |
| XTTS-v2 (Coqui) | Coqui Public Model License (non-commercial) | Yes | Yes | ~2.1 GB | No: too slow without a GPU | Rejected (licence, hardware) |
| Fish Speech / OpenAudio S1-mini | Research/community licence (not OSI); weights gated | Yes | Yes | GB-scale | No: GPU-oriented | Rejected (licence, hardware) |
| OpenVoice V2 | MIT | No | Yes | Not measured (needs a base TTS as well) | Not measured | Rejected (no Arabic; built for voice cloning) |
| MeloTTS | MIT | No | Yes | Not measured | Not measured | Rejected (no Arabic) |
| MMS-TTS (Meta; `facebook/mms-tts-ara`, `-eng`) | CC-BY-NC-4.0 | Yes | Yes | Not measured | Not measured | Rejected (non-commercial licence) |
| Habibi-TTS (dialectal Arabic, F5-based) | CC-BY-NC-SA (unified); the MSA model is marked Apache in its README | Yes | No | ~10.8 GB repository | No | Rejected (size, licence ambiguity) |
| Parler-TTS mini | Apache-2.0 | No | Yes | 3.75 GB | No | Rejected |
| KittenTTS nano | Apache-2.0 | No | Yes | 24 MB | Excellent | Rejected (no Arabic; quality) |
| Dia | Apache-2.0 | No | Yes | 12.9 GB | No | Rejected |
| IndexTTS-2 | Licence not tagged | No | Yes | 5.9 GB | No | Rejected |
| NVIDIA Magpie multilingual, NeuTTS Air | Gated / custom | — | — | — | — | Not evaluated (gated) |

Piper voice licences, from each MODEL_CARD:

| Voice | Licence |
|---|---|
| `ar_JO-clartts-medium` | CC-BY-4.0. ClArTTS dataset: Classical Arabic audiobook, one male speaker. Requires Piper ≥ 1.5. |
| `ar_JO-kareem` | Dataset licence "See URL", and that URL now returns 404, so the licence cannot be verified. **Avoid.** |
| `en_GB-northern_english_male` | CC-BY-SA-4.0 (OpenSLR 83) |
| `en_GB-vctk` | CC-BY-4.0 |
| `en_GB-alan` | All rights reserved; not for commercial use |
| `en_GB-semaine` | CC-BY-NC-SA-4.0 |
| `en_US-ryan-high` | CC-BY-NC-SA-4.0 |

## 4. Measurements

**Setup.** The container CPU is an Intel Xeon at 2.10 GHz, 4 vCPU, with AVX-512. ONNX Runtime 1.32.0 was
limited to **2 intra-op threads** and pinned to two cores (`taskset -c 0,1`), to approximate the Celeron's two
cores. Synthesis time is the faster of two runs, after a warm-up. Six fixed texts were used, three English and
three Arabic, with a technical sentence that includes numbers. Scripts:
- `scripts/voice/bench_tts.py` (speed and memory);
- `scripts/voice/asr_roundtrip.py` (intelligibility and pitch).

**This CPU is not the Celeron.** Expect the reference Chromebook to be about 2–4× slower; nothing here is a
Chromebook result (gate P-3 in `docs/capability-quality-gates.md`).

### 4.1 Speed and memory

| Engine | Voice | Output | Load s | RSS after load MB | Peak RSS MB | Lang | RTF | First sentence s |
|---|---|---|---|---|---|---|---|---|
| Supertonic 3 (8 steps, speed 1.05) | M1 | 44.1 kHz | 0.63 | 487 | 557 | en / ar | 0.20–0.23 / 0.19–0.22 | 0.55 / 0.54 |
| Supertonic 3 | M2 | 44.1 kHz | 0.69 | 487 | 552 | en / ar | 0.21–0.22 / 0.19–0.22 | 0.61 / 0.57 |
| Supertonic 3 | M3 | 44.1 kHz | 0.65 | 487 | 534 | en / ar | 0.20–0.23 / 0.19–0.22 | 0.55 / 0.56 |
| Supertonic 3 | M4 | 44.1 kHz | 0.66 | 487 | 551 | en / ar | 0.19–0.22 / 0.19–0.20 | 0.58 / 0.62 |
| Supertonic 3 | M5 | 44.1 kHz | 0.62 | 487 | 554 | en / ar | 0.19–0.21 / 0.19–0.20 | 0.56 / 0.52 |
| Kokoro int8 | bm_george | 24 kHz | 0.60 | 209 | 614 | en | 0.43–0.46 | 0.64 |
| Kokoro int8 | bm_fable | 24 kHz | 0.67 | 210 | 588 | en | 0.42–0.43 | 0.64 |
| Kokoro int8 | bm_lewis | 24 kHz | 0.64 | 210 | 626 | en | 0.47–0.53 | 0.78 |
| Kokoro int8 | bm_daniel | 24 kHz | 0.58 | 210 | 585 | en | 0.45–0.50 | 0.62 |
| Kokoro int8 | am_michael | 24 kHz | 0.61 | 209 | 617 | en | 0.46–0.49 | 0.69 |
| Kokoro int8 | am_fenrir | 24 kHz | 0.57 | 210 | 618 | en | 0.43–0.48 | 0.52 |
| Kokoro fp32 | bm_george | 24 kHz | 0.89 | 465 | 869 | en | 0.41–0.42 | 0.64 |
| Piper (medium) | ar_JO-clartts | 22.05 kHz | 0.41 | 154 | 362 | ar | 0.06 | 0.09 |
| Piper (medium) | en_GB-northern_english_male | 22.05 kHz | 0.36 | 154 | 308 | en | 0.05 | 0.05 |
| Piper (high), excluded | jarvis (timing only, no audio kept) | 22.05 kHz | 1.23 | 208 | 338 | en | 0.30–0.32 | 0.22 |

RTF is synthesis time divided by audio duration; below 1 is faster than real time. "First sentence" is the
time to synthesise a short first sentence ("Good evening." / "مساء الخير."): the latency before speech starts
when streaming sentence by sentence.

### 4.2 Intelligibility (ASR round-trip) and pitch

Every sample was transcribed with faster-whisper `small` (int8, beam 5, language forced) and compared with the
input text:
- **English:** word error rate, with numbers normalised.
- **Arabic:** character error rate, after removing diacritics, normalising alef, ta marbuta, ya and hamza forms, and writing spoken numbers as words.

Pitch is an autocorrelation F0 track (60–300 Hz).

| Engine | Voice | EN WER (3 utterances) | AR CER (3 utterances) | F0 median Hz (en / ar) | F0 range, semitones 10–90 % (en / ar) | Words per minute (en / ar) |
|---|---|---|---|---|---|---|
| Supertonic 3 | M1 | 0 / 0 / 0 | 0.019 / 0.027 / 0.012 | 142 / 134 | 8.9 / 8.4 | 139 / 85 |
| Supertonic 3 | M2 | 0 / 0 / 0 | 0.037 / 0.027 / 0.012 | 103 / 99 | 4.2 / 4.8 | 142 / 87 |
| Supertonic 3 | **M3** | 0 / 0 / 0 | **0.019 / 0.027 / 0.000** | **105 / 102** | 5.3 / 5.5 | 171 / 102 |
| Supertonic 3 | M4 | 0 / 0 / 0 | 0.019 / 0.013 / 0.012 | 118 / 119 | 6.7 / 7.6 | 149 / 91 |
| Supertonic 3 | M5 | 0 / 0 / 0 | 0.019 / 0.040 / 0.012 | 99 / 98 | 6.3 / 4.4 | 140 / 85 |
| Kokoro int8 | bm_george | 0 / 0 / 0 | — | 140 | 6.8 | 140 |
| Kokoro int8 | bm_fable | 0 / 0 / 0 | — | 123 | 7.9 | 160 |
| Kokoro int8 | bm_lewis | 0 / 0 / 0 | — | 113 | 7.1 | 145 |
| Kokoro int8 | bm_daniel | 0 / 0 / 0 | — | 126 | 5.2 | 164 |
| Kokoro int8 | am_michael | 0 / 0 / 0 | — | 118 | 7.8 | 140 |
| Kokoro int8 | am_fenrir | 0 / 0 / 0 | — | 136 | 11.0 | 146 |
| Kokoro fp32 | bm_george | 0 / 0 / 0 | — | 142 | 6.6 | 140 |
| Piper | ar_JO-clartts | — | 0.056 / 0.067 / 0.025 | — / 112 | — / 5.2 | — / 113 |
| Piper | en_GB-northern_english_male | 0 / 0.045 / 0.056 | — | 104 | 5.6 | 172 |

**Repeatability.** Supertonic (flow matching) and Piper (VITS) sample random noise during synthesis, so every
run produces slightly different audio. A second, independent run of the repository scripts gave:

| Voice | AR CER, run 1 | AR CER, run 2 | EN WER, both runs |
|---|---|---|---|
| Supertonic M3 | 0.019 / 0.027 / 0.000 | 0.019 / 0.040 / 0.000 | 0 |
| Piper ClArTTS | 0.056 / 0.067 / 0.025 | 0.093 / 0.067 / 0.099 | — |
| Kokoro bm_george | — | — | 0 |

The ranking did not change between runs. Run 2's RTF for M3 was 0.20–0.24, and Piper ClArTTS peak RSS was 486 MB
against 362 MB in run 1. Each figure above is a single draw; differences of a few hundredths are noise.

### 4.3 What these numbers do and do not show

- They show that each voice is **intelligible to an ASR model**, and they show its pitch, pace and speed. They do **not** show naturalness, accent, timbre or whether the voice sounds like a refined assistant. **I cannot hear audio**, so no claim about how these voices sound is made here.
- The directive requires listening before a voice is accepted. The sample WAV files were generated so that the owner can listen; that listening test is the acceptance step (gate A-1).
- ASR round-trip is a proxy that can miss prosody errors. Arabic CER is computed on undiacritised text, so it does not test case endings, which ClArTTS (Classical Arabic) pronounces in full.

## 5. Selection (provisional, pending the owner's listening test)

**Recommended default: Supertonic 3, voice style M3, for both Arabic and English.**

| Reason | Evidence |
|---|---|
| One voice identity in both languages. The same speaker in Arabic and English matches the "one identity" principle. | Kokoro has no Arabic, so pairing it with Piper would mean two different speakers. |
| Best measured Arabic intelligibility | M3 CER 0.000–0.027 against Piper ClArTTS 0.025–0.067 |
| Deep, steady register | M3 F0 ≈ 102–105 Hz with a narrow 5.3–5.5 semitone range: calm, not sing-song. M5 (≈ 98 Hz) is a deeper alternative. |
| Speed | RTF ≈ 0.2 on 2 threads of the test CPU, about 2× faster than Kokoro there, with first audio in ≈ 0.55 s |
| Fidelity | 44.1 kHz output, against 24 kHz for Kokoro and 22.05 kHz for Piper |
| No GPL dependency | Supertonic uses its own Unicode text indexer. Kokoro's and Piper's phonemisers use espeak-ng (GPL-3.0), and the Piper engine itself is GPL-3.0. |

M3 speaks quickly in English (171 words per minute). A refined assistant delivery suggests a speed of about
0.95 instead of the default 1.05; this must be confirmed by listening.

**Risks of this choice**, and how each is handled:

1. **Upstream is archived.** Development ended; the repository was archived on 2026-09-09 ("No updates, bug fixes, security patches, or support will be provided"). Mitigation:
   - The weights are pinned by hash.
   - Inference is plain ONNX Runtime, which is maintained.
   - The MIT pre- and post-processing (text indexer, chunking) is small enough to be held in V.E.C.T.O.R.'s own adapter, so the archived `supertonic` Python package is not a runtime dependency.
2. **OpenRAIL-M use restrictions** (Attachment A). These are compatible with a personal assistant but must be honoured:
   - (e): disclose machine-generated content when it is published as a bot.
   - (g): no impersonation.
   - (l): no medical advice. This is already a V.E.C.T.O.R. rule.

   Section 6 maps each restriction to a control.
3. **Size and RAM.** 400 MB on disk (the USB drive, ADR-0007) and about 490–560 MB RSS. On a 4 GB machine the voice worker must load lazily and unload when idle (`docs/voice-model-integration.md` §5). An int8 quantisation of `vector_estimator.onnx` (257 MB) could cut this by about 4×, but its quality is unmeasured: it is Phase C work, accepted only if it passes the same round-trip test and the owner's listening test.
4. **Accent.** The Supertonic M styles are not described as British. If the owner wants a British English accent, the explicit alternative is Kokoro `bm_george` or `bm_fable` for English (Apache-2.0), with Arabic still on Supertonic. The owner makes that choice; the system never makes it automatically.

**Alternatives the owner can choose explicitly** (all downloadable and verifiable by the same script):

| Option | English | Arabic | When to choose it |
|---|---|---|---|
| A (recommended) | Supertonic M3 | Supertonic M3 | One identity, best Arabic |
| B | Kokoro bm_george or bm_fable | Supertonic M3 | British English |
| C (low power) | Piper northern_english_male | Piper ar_JO-clartts | The Chromebook cannot run A or B in real time. CC-BY / CC-BY-SA voices; GPL engine. |

## 6. OpenRAIL-M restrictions mapped to V.E.C.T.O.R. controls

| Restriction (Attachment A) | Control |
|---|---|
| (a) unlawful use; (f) harassment; (k) discrimination | Guardian policy; the assistant speaks only its own responses |
| (e) undisclosed machine-generated content | Spoken output stays local to the owner. Any future feature that publishes audio must label it as synthetic (a Guardian rule for the publishing tool). |
| (g) impersonation and deepfakes | Only the built-in style presets are offered. Voice cloning is not implemented, and a reference-audio input is refused. |
| (l) medical advice | The existing "no medical diagnosis or treatment claims" rule applies to everything the voice speaks |
| (d) harmful personal data | Existing redaction and Guardian privacy rules |
| (h) and (m) automated legal decisions, law enforcement | Out of scope for V.E.C.T.O.R. |

## 7. Staging status

The selected model and alternatives B and C were downloaded to a local **staging** directory outside the
repository and verified. Git-LFS files were checked against their SHA-256 and small files against their Git
blob SHA-1, each pinned to a repository revision. The lock file pins 34 files; all 34 re-verify with
`fetch_voice_models.py --verify-only`, and a fresh download of `piper-low-power` (121 MB) also verified.
Four other files were downloaded for the research: the excluded voice's config and model card, and the Kokoro
README and voice list. They are not in the lock. The lock pins:

| Set | Repository | Revision | Files |
|---|---|---|---|
| `supertonic-3` (selected) | `supertone-oss-archive/supertonic-3` | `aafc6e32416a…` | `onnx/*` (4 models, config, indexer), `voice_styles/M1–M5.json`, LICENSE, README, config (400 MB) |
| `kokoro-en`, `kokoro-en-fp32` | `onnx-community/Kokoro-82M-v1.0-ONNX` | `1939ad2a8e41…` | int8 model (92 MB) and, separately, fp32 (326 MB); six voices |
| `piper-low-power` | `rhasspy/piper-voices` | `3aa81dc90fa0…` | Two medium voices and their MODEL_CARDs (126 MB) |
| `asr-eval` (evaluation only) | `Systran/faster-whisper-small` | `536b0662742c…` | ASR model for the round-trip check (486 MB) |

The pinned list is `scripts/voice/voice-models.lock.json`, and `scripts/voice/fetch_voice_models.py`
downloads and verifies it. **No voice has been activated**, because the repository has no voice path yet.
Activation waits for the integration (`docs/voice-model-integration.md`) and the owner's listening test.
