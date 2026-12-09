#!/usr/bin/env python3
"""Speed and memory benchmark for one TTS engine and voice (one fresh process per run).

    taskset -c 0,1 python -I scripts/voice/bench_tts.py supertonic3 M3 en,ar --out samples
    taskset -c 0,1 python -I scripts/voice/bench_tts.py kokoro-int8 bm_george en --out samples
    taskset -c 0,1 python -I scripts/voice/bench_tts.py piper clartts ar --out samples
    taskset -c 0,1 python -I scripts/voice/bench_tts.py piper other en \
        --model X.onnx --config X.onnx.json --no-save

Engines: supertonic3, kokoro-int8, kokoro-fp32, piper. Models are read from the staging directory
that fetch_voice_models.py fills (``--models``). ONNX Runtime is limited to ``--threads`` intra-op
threads (default 2, the reference Chromebook's Celeron has two cores); run it under
``taskset -c 0,1`` to pin it as well. Prints one JSON line: load time, RSS after load, peak RSS,
and per utterance the audio duration, the best of two synthesis times, the real-time factor,
peak and RMS level; per language the warm-up and the time to synthesise a short first sentence.
With ``--no-save`` the audio is discarded after timing (used for a voice that is only measured).
Evaluation tooling only: requirements in requirements-eval.txt, not a product dependency.
"""

from __future__ import annotations

import argparse
import json
import os
import resource
import sys
import time
from pathlib import Path

import numpy as np
import onnxruntime as ort
import psutil
import soundfile as sf

HERE = Path(__file__).resolve().parent
TEXTS = json.loads((HERE / "eval-texts.json").read_text(encoding="utf-8"))
PIPER_VOICES = {
    "clartts": "rhasspy__piper-voices/ar/ar_JO/clartts/medium/ar_JO-clartts-medium.onnx",
    "northern_english_male": "rhasspy__piper-voices/en/en_GB/northern_english_male/medium/"
    "en_GB-northern_english_male-medium.onnx",
}


def default_models() -> Path:
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "vector" / "models" / "voice"


ap = argparse.ArgumentParser(
    description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
)
ap.add_argument("engine", choices=["supertonic3", "kokoro-int8", "kokoro-fp32", "piper"])
ap.add_argument("voice")
ap.add_argument("langs", help="comma-separated: en, ar")
ap.add_argument("--models", type=Path, default=default_models())
ap.add_argument("--out", type=Path, default=Path("samples"))
ap.add_argument("--threads", type=int, default=2)
ap.add_argument("--no-save", action="store_true")
ap.add_argument("--model", type=Path, help="piper: a local .onnx voice instead of a staged one")
ap.add_argument("--config", type=Path, help="piper: the voice's .onnx.json when --model is given")
args = ap.parse_args()

_Session = ort.InferenceSession


class _LimitedSession(_Session):  # type: ignore[misc,valid-type]
    """Every engine below builds its ONNX sessions through this class: the limit applies to all."""

    def __init__(self, path, sess_options=None, **kw):
        so = sess_options or ort.SessionOptions()
        so.intra_op_num_threads = args.threads
        so.inter_op_num_threads = 1
        super().__init__(path, sess_options=so, **kw)


ort.InferenceSession = _LimitedSession
args.out.mkdir(parents=True, exist_ok=True)
proc = psutil.Process()
t0 = time.perf_counter()

if args.engine == "supertonic3":
    from supertonic import TTS

    root = args.models / "supertone-oss-archive__supertonic-3"
    tts = TTS(model="supertonic-3", model_dir=str(root), auto_download=False)
    style = tts.get_voice_style_from_path(str(root / "voice_styles" / f"{args.voice}.json"))

    def synth(text: str, lang: str) -> tuple[np.ndarray, int]:
        wav, _ = tts.synthesize(text, voice_style=style, lang=lang)
        return np.asarray(wav, dtype=np.float32).reshape(-1), tts.sample_rate

elif args.engine.startswith("kokoro"):
    import tempfile

    from kokoro_onnx import Kokoro

    root = args.models / "onnx-community__Kokoro-82M-v1.0-ONNX"
    onnx = (
        root / "onnx" / ("model_quantized.onnx" if args.engine == "kokoro-int8" else "model.onnx")
    )
    vec = np.fromfile(root / "voices" / f"{args.voice}.bin", dtype=np.float32).reshape(-1, 1, 256)
    npz = Path(tempfile.mkdtemp()) / "voices.npz"  # kokoro-onnx reads voices from an npz archive
    np.savez(npz, **{args.voice: vec})
    tts = Kokoro(str(onnx), str(npz))
    klang = "en-gb" if args.voice.startswith("b") else "en-us"  # b* = British voices

    def synth(text: str, lang: str) -> tuple[np.ndarray, int]:
        audio, sr = tts.create(text, voice=args.voice, speed=1.0, lang=klang)
        return np.asarray(audio, dtype=np.float32), sr

else:
    from piper_tts import PiperVoice

    model = args.model or args.models / PIPER_VOICES[args.voice]
    config = args.config or Path(str(model) + ".json")
    voice = PiperVoice.load(str(model), config_path=str(config), download_dir=str(args.out))

    def synth(text: str, lang: str) -> tuple[np.ndarray, int]:
        chunks = list(voice.synthesize(text))
        return np.concatenate([c.audio_float_array for c in chunks]).astype(np.float32), chunks[
            0
        ].sample_rate


load_s = time.perf_counter() - t0
rss_load = proc.memory_info().rss
results: list[dict] = []
for lang in args.langs.split(","):
    tw = time.perf_counter()
    synth(
        TEXTS["first_sentence"][lang], lang
    )  # warm-up: first call builds caches, loads diacritisers
    warm_s = time.perf_counter() - tw
    tf = time.perf_counter()
    synth(TEXTS["first_sentence"][lang], lang)
    first_s = time.perf_counter() - tf
    for i, text in enumerate(TEXTS["utterances"][lang], 1):
        times = []
        for _ in range(2):
            ts = time.perf_counter()
            audio, sr = synth(text, lang)
            times.append(time.perf_counter() - ts)
        dur = len(audio) / sr
        name = f"{args.engine}_{args.voice}_{lang}{i}.wav"
        if not args.no_save:
            sf.write(args.out / name, audio, sr, subtype="PCM_16")
        results.append(
            {
                "lang": lang,
                "utt": i,
                "file": None if args.no_save else name,
                "sr": sr,
                "audio_s": round(dur, 3),
                "synth_s": round(min(times), 3),
                "rtf": round(min(times) / dur, 3),
                "peak": round(float(np.max(np.abs(audio))), 3),
                "rms_dbfs": round(float(20 * np.log10(np.sqrt(np.mean(audio**2)) + 1e-9)), 1),
                "chars": len(text),
            }
        )
    results.append(
        {"lang": lang, "warmup_s": round(warm_s, 3), "first_sentence_s": round(first_s, 3)}
    )

json.dump(
    {
        "engine": args.engine,
        "voice": args.voice,
        "threads": args.threads,
        "load_s": round(load_s, 3),
        "rss_after_load_mb": round(rss_load / 2**20, 1),
        "peak_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1),
        "saved": not args.no_save,
        "results": results,
    },
    sys.stdout,
    ensure_ascii=False,
)
print()
