"""Speak the requests of requests30.json with voices that are not VECTOR's own (M3), one WAV each.

    python make_requests.py <requests.json> <supertonic-model-dir with other voice_styles> <out-dir>

The speakers (M1, M2, M4, M5) take turns; soft room noise is added at 25 dB below the speech. These are
synthetic speakers: they test the whole chain repeatably, but they do not stand in for the owner's voice.
"""

from __future__ import annotations

import json
import sys
import wave
from pathlib import Path

import numpy as np

from vector.voice import tts as adapter

VOICES = ("M1", "M2", "M4", "M5")


def main() -> None:
    spec, models, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    out.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(7)
    speakers = {}
    for i, r in enumerate(json.loads(spec.read_text())["requests"]):
        voice = VOICES[i % len(VOICES)]
        if voice not in speakers:  # the product loads M3 only; another style just for this file
            adapter.SELECTED_STYLE = voice
            speakers[voice] = adapter.SupertonicVoice(models, seed=i)
            speakers[voice].load()
        chunks = list(speakers[voice].synthesize(r["text"], language=r["lang"]))
        audio = np.concatenate([np.frombuffer(c.pcm16, "<i2") for c in chunks]).astype(np.float32)
        level = float(np.sqrt(np.mean(audio**2)))
        audio += rng.normal(0, level * 10 ** (-25 / 20), audio.size)
        with wave.open(str(out / f"{r['id']}.wav"), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(chunks[0].sample_rate)
            w.writeframes(np.clip(audio, -32768, 32767).astype("<i2").tobytes())
        print(r["id"], voice, f"{audio.size / chunks[0].sample_rate:.1f} s")


main()
