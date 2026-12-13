#!/usr/bin/env python3
"""Speech-to-text evaluation on real recorded speech (evaluation tooling, not product code).

    python -I scripts/voice/eval_stt.py MODEL_DIR --set fleurs-en DATA/fleurs/en_us --n 60 --out r.jsonl
    python -I scripts/voice/eval_stt.py MODEL_DIR --set fleurs-ar DATA/fleurs/ar_eg --n 60 --noise babble:5
    python -I scripts/voice/eval_stt.py MODEL_DIR --set egy DATA/egy_youtube --n 50

Sets:
- ``fleurs-en`` / ``fleurs-ar``: Google FLEURS test split (CC-BY-4.0), read speech. The Arabic set is
  read by Egyptian speakers, but the sentences are Modern Standard Arabic.
- ``egy``: a directory with ``wav/NNN.wav`` and ``refs.tsv`` (id, transcript), e.g. colloquial Egyptian
  Arabic clips. Its source and licence must be recorded alongside the results.

For each utterance it records: the reference, the hypothesis, word and character errors after
normalisation (Arabic: diacritics, tatweel, alef/ya/ta-marbuta forms and punctuation; English: case and
punctuation), decode time and audio duration, and the language Whisper detects without a hint.
``--noise kind:snr`` mixes noise at that signal-to-noise ratio before decoding: ``white`` or ``babble``
(four other utterances of the same set, summed). Utterances are taken in a fixed order (sorted ids), so
every model sees the same audio. Prints a JSON summary line; ``--out`` appends per-utterance JSON lines.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import unicodedata
from pathlib import Path

import numpy as np
import soundfile as sf
from faster_whisper import WhisperModel

AR_DIACRITICS = re.compile("[ؐ-ًؚ-ٰٟۖ-ۭـ]")
PUNCT = re.compile(r"[^\w\s']|_", re.UNICODE)


def norm(text: str, lang: str) -> str:
    t = unicodedata.normalize("NFKC", text)
    if lang == "ar":
        t = AR_DIACRITICS.sub("", t)
        t = re.sub("[إأآٱ]", "ا", t)
        t = t.replace("ى", "ي").replace("ة", "ه").replace("ؤ", "و").replace("ئ", "ي")
        t = re.sub("[٠-٩]", lambda m: str(ord(m.group()) - 0x660), t)
        t = t.replace("'", " ")
    else:
        t = t.lower().replace("’", "'")
    t = PUNCT.sub(" ", t)
    return re.sub(r"\s+", " ", t).strip()


def edits(ref: list[str], hyp: list[str]) -> int:
    prev = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, 1):
        cur = [i] + [0] * len(hyp)
        for j, h in enumerate(hyp, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (r != h))
        prev = cur
    return prev[-1]


def load_set(kind: str, root: Path) -> list[tuple[str, Path, str]]:
    if kind.startswith("fleurs"):
        rows = {}
        for line in (root / "test.tsv").read_text(encoding="utf-8").splitlines():
            f = line.split("\t")
            rows.setdefault(f[1], f[2])  # file -> raw transcription (first entry per file)
        return [(k, root / "test" / k, v) for k, v in sorted(rows.items())]
    out = []
    for line in (root / "refs.tsv").read_text(encoding="utf-8").splitlines():
        i, ref = line.split("\t", 1)
        out.append((i, root / "wav" / f"{i}.wav", ref))
    return sorted(out)


def read16k(path: Path) -> np.ndarray:
    a, sr = sf.read(path, dtype="float32", always_2d=True)
    a = a.mean(axis=1)
    if sr != 16000:
        n = int(round(len(a) * 16000 / sr))
        a = np.interp(np.linspace(0, len(a) - 1, n), np.arange(len(a)), a).astype(np.float32)
    return a


def mix(clean: np.ndarray, noise: np.ndarray, snr_db: float) -> np.ndarray:
    noise = np.resize(noise, clean.shape)
    ps, pn = float(np.mean(clean**2)) + 1e-12, float(np.mean(noise**2)) + 1e-12
    out = clean + noise * np.sqrt(ps / (pn * 10 ** (snr_db / 10)))
    return (out / max(1.0, float(np.abs(out).max()))).astype(np.float32)


def decode_guards(seconds: float) -> dict[str, object]:
    """Copy of vector.voice.stt.decode_guards (this script runs outside the backend package)."""
    return {
        "temperature": 0.0,
        "no_repeat_ngram_size": 4,
        "max_new_tokens": min(440, int(TOKENS_PER_S * seconds) + 16),
    }


TOKENS_PER_S = 12


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("model", type=Path)
    ap.add_argument("--set", required=True, choices=["fleurs-en", "fleurs-ar", "egy"])
    ap.add_argument("data", type=Path)
    ap.add_argument("--n", type=int, default=60)
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--beam", type=int, default=1)
    ap.add_argument("--compute", default="int8")
    ap.add_argument("--noise", default="", help="white:SNR or babble:SNR")
    ap.add_argument("--out", type=Path)
    ap.add_argument(
        "--guard",
        action="store_true",
        help="decode with the product's loop guards (vector.voice.stt.decode_guards)",
    )
    args = ap.parse_args()

    lang = "en" if args.set == "fleurs-en" else "ar"
    items = load_set(args.set, args.data)[: args.n]
    t0 = time.perf_counter()
    model = WhisperModel(
        str(args.model), device="cpu", compute_type=args.compute, cpu_threads=args.threads
    )
    load_s = time.perf_counter() - t0
    rng = np.random.default_rng(7)
    pool = (
        [read16k(p) for _, p, _ in items[: min(12, len(items))]]
        if args.noise.startswith("babble")
        else []
    )

    tot = {"we": 0, "wn": 0, "ce": 0, "cn": 0, "audio": 0.0, "dec": 0.0, "lid_ok": 0, "n": 0}
    for idx, (uid, path, ref) in enumerate(items):
        audio = read16k(path)
        if args.noise:
            kind, snr = args.noise.split(":")
            if kind == "white":
                noise = rng.standard_normal(len(audio)).astype(np.float32)
            else:
                others = [pool[(idx + k) % len(pool)] for k in range(1, 5)]
                noise = sum(np.resize(o, audio.shape) for o in others)
            audio = mix(audio, noise, float(snr))
        lid, lid_p = model.detect_language(audio)[:2]
        ts = time.perf_counter()
        segs, _info = model.transcribe(
            audio,
            language=lang,
            beam_size=args.beam,
            vad_filter=False,
            condition_on_previous_text=False,
            **(decode_guards(len(audio) / 16000) if args.guard else {}),
        )
        hyp = " ".join(s.text.strip() for s in segs)
        dec = time.perf_counter() - ts
        r, h = norm(ref, lang), norm(hyp, lang)
        we, ce = (
            edits(r.split(), h.split()),
            edits(list(r.replace(" ", "")), list(h.replace(" ", ""))),
        )
        dur = len(audio) / 16000
        tot["we"] += we
        tot["wn"] += len(r.split())
        tot["ce"] += ce
        tot["cn"] += len(r.replace(" ", ""))
        tot["audio"] += dur
        tot["dec"] += dec
        tot["lid_ok"] += lid == lang
        tot["n"] += 1
        if args.out:
            with args.out.open("a", encoding="utf-8") as f:
                f.write(
                    json.dumps(
                        {
                            "model": args.model.name + ("+guard" if args.guard else ""),
                            "set": args.set,
                            "noise": args.noise,
                            "id": uid,
                            "ref": ref,
                            "hyp": hyp,
                            "wer": we / max(1, len(r.split())),
                            "cer": ce / max(1, len(r.replace(" ", ""))),
                            "dur": round(dur, 2),
                            "dec": round(dec, 3),
                            "lid": lid,
                            "lid_p": round(float(lid_p), 3),
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
    print(
        json.dumps(
            {
                "model": args.model.name + ("+guard" if args.guard else ""),
                "set": args.set,
                "noise": args.noise or "clean",
                "n": tot["n"],
                "beam": args.beam,
                "threads": args.threads,
                "load_s": round(load_s, 2),
                "wer": round(tot["we"] / max(1, tot["wn"]), 4),
                "cer": round(tot["ce"] / max(1, tot["cn"]), 4),
                "rtf": round(tot["dec"] / max(1e-9, tot["audio"]), 3),
                "audio_min": round(tot["audio"] / 60, 1),
                "lid_acc": round(tot["lid_ok"] / max(1, tot["n"]), 3),
            }
        )
    )
    sys.stdout.flush()


if __name__ == "__main__":
    main()
