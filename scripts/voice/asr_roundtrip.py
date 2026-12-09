#!/usr/bin/env python3
"""Objective checks of generated voice samples: a proxy for listening, never a replacement.

    python -I scripts/voice/asr_roundtrip.py samples <faster-whisper-small dir> eval.json

For every ``<engine>_<voice>_<lang><n>.wav`` written by bench_tts.py:
- ASR round-trip with faster-whisper small (int8, CPU, beam 5, language forced). English is scored
  as word error rate, Arabic as character error rate after removing diacritics and normalising
  alef, ta marbuta, ya and hamza forms; digits the ASR writes are mapped back to the words of the
  text first (eval-texts.json), so "3.2" is not counted as an error against "three point two".
- Pitch: an autocorrelation F0 track (60-300 Hz, voicing threshold 0.55): median, and the 10-90 %
  range in semitones (how varied the delivery is).
- Speaking rate (words per minute of the text) and clipped samples.
Prints one JSON line per file and a Markdown summary table; writes all rows to the output JSON.
"""

from __future__ import annotations

import json
import re
import statistics as st
import sys
import unicodedata
from pathlib import Path

import numpy as np
import soundfile as sf
from faster_whisper import WhisperModel

HERE = Path(__file__).resolve().parent
TEXTS = json.loads((HERE / "eval-texts.json").read_text(encoding="utf-8"))
NUMBERS = TEXTS["numbers_as_words"]
NUMBER = re.compile(r"\d+(?:[.,٫]\d+)?")
AR_DIAC = re.compile("[ؐ-ًؚ-ٰٟۖ-ۭـ]")
NOT_AR = re.compile("[^ء-ي ]+")
AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
NAME = re.compile(r"(.+?)_(.+)_(en|ar)(\d)\.wav$")


def spell_numbers(s: str, lang: str) -> str:
    return NUMBER.sub(
        lambda m: f" {NUMBERS[lang].get(re.sub('[,٫]', '.', m.group(0)), m.group(0))} ", s
    )


def norm_en(s: str) -> list[str]:
    s = spell_numbers(s.lower(), "en")
    return re.sub(r"[^a-z' ]+", " ", s).split()


def norm_ar(s: str) -> str:
    s = spell_numbers(unicodedata.normalize("NFKC", s).translate(AR_DIGITS), "ar")
    s = AR_DIAC.sub("", s)
    s = re.sub("[إأآٱ]", "ا", s)
    s = s.replace("ة", "ه").replace("ى", "ي").replace("ؤ", "و").replace("ئ", "ي")
    return re.sub(r"\s+", " ", NOT_AR.sub(" ", s)).strip()


def edit(a: list, b: list) -> int:
    d = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        prev, d[0] = d[0], i
        for j, y in enumerate(b, 1):
            prev, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, prev + (x != y))
    return d[-1]


def resample(x: np.ndarray, sr: int, to: int = 16000) -> np.ndarray:
    """Band-limited (FFT) resampling of a whole clip."""
    n = round(len(x) * to / sr)
    spec = np.fft.rfft(x)
    keep = np.zeros(n // 2 + 1, dtype=complex)
    k = min(len(keep), len(spec))
    keep[:k] = spec[:k]
    return (np.fft.irfft(keep, n) * (n / len(x))).astype(np.float32)


def f0_track(x16: np.ndarray, sr: int = 16000) -> np.ndarray:
    frame, hop = 640, 160
    lo, hi = sr // 300, sr // 60
    f0 = []
    for s in range(0, len(x16) - frame, hop):
        w = x16[s : s + frame] * np.hanning(frame)
        if np.sqrt(np.mean(w**2)) < 0.01:
            continue
        ac = np.correlate(w, w, "full")[frame - 1 :]
        ac /= ac[0] + 1e-12
        lag = lo + int(np.argmax(ac[lo:hi]))
        if ac[lag] > 0.55:
            f0.append(sr / lag)
    return np.array(f0)


def main() -> None:
    samples, model_dir, out = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3])
    asr = WhisperModel(model_dir, device="cpu", compute_type="int8", cpu_threads=4)
    rows = []
    for path in sorted(samples.glob("*.wav")):
        m = NAME.match(path.name)
        if not m:
            continue
        engine, voice, lang, utt = m.group(1), m.group(2), m.group(3), int(m.group(4))
        audio, sr = sf.read(path, dtype="float32")
        audio16 = resample(audio, sr)  # an array, so faster-whisper does not need its audio decoder
        segs, _ = asr.transcribe(
            audio16, language=lang, beam_size=5, vad_filter=False, condition_on_previous_text=False
        )
        hyp = " ".join(s.text for s in segs).strip()
        ref = TEXTS["utterances"][lang][utt - 1]
        if lang == "en":
            r, h = norm_en(ref), norm_en(hyp)
            metric, err = "wer", edit(r, h) / max(1, len(r))
        else:
            r2, h2 = norm_ar(ref).replace(" ", ""), norm_ar(hyp).replace(" ", "")
            metric, err = "cer", edit(list(r2), list(h2)) / max(1, len(r2))
        f0 = f0_track(audio16)
        rows.append(
            {
                "engine": engine,
                "voice": voice,
                "lang": lang,
                "utt": utt,
                "file": path.name,
                "metric": metric,
                "error": round(err, 3),
                "asr": hyp,
                "f0_median_hz": round(float(np.median(f0)), 1) if f0.size else None,
                "f0_range_st": round(
                    float(12 * np.log2(np.percentile(f0, 90) / np.percentile(f0, 10))), 1
                )
                if f0.size > 10
                else None,
                "words_per_min": round(60 * len(ref.split()) / (len(audio) / sr), 1),
                "clipped_samples": int(np.sum(np.abs(audio) > 0.999)),
            }
        )
        print(json.dumps(rows[-1], ensure_ascii=False), flush=True)
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")

    groups: dict[tuple[str, str, str], list[dict]] = {}
    for r in rows:
        groups.setdefault((r["engine"], r["voice"], r["lang"]), []).append(r)
    cols = ("engine", "voice", "lang", "metric", "per utterance", "mean", "F0 median Hz")
    cols += ("F0 range st", "words/min")
    print("\n| " + " | ".join(cols) + " |")
    print("|" + "---|" * len(cols))
    for (engine, voice, lang), g in groups.items():
        g.sort(key=lambda r: r["utt"])
        errs = [r["error"] for r in g]
        f0s = [r["f0_median_hz"] for r in g if r["f0_median_hz"]]
        rng = [r["f0_range_st"] for r in g if r["f0_range_st"]]
        cells = [engine, voice, lang, g[0]["metric"], ", ".join(f"{e:.3f}" for e in errs)]
        cells += [f"{st.mean(errs):.3f}", f"{st.median(f0s) if f0s else 0:.0f}"]
        cells += [f"{st.median(rng) if rng else 0:.1f}"]
        cells += [f"{st.median(r['words_per_min'] for r in g):.0f}"]
        print("| " + " | ".join(cells) + " |")


if __name__ == "__main__":
    main()
