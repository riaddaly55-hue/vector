#!/usr/bin/env python3
"""Drive a running gateway's voice socket with real recorded speech and measure the result.

    python voice_ws_check.py --url-file URLFILE --wav scenario.wav [--wav ...] --out report.json \
        [--server-pid PID] [--audio-dir DIR] [--wake]

This is the "microphone" for a headless end-to-end check: each WAV (16 kHz mono PCM16) is streamed
to ``/api/v1/voice`` in real time, frame by frame, exactly as the browser capture worklet sends it.
The client also plays the part of the audio player: it schedules every received chunk on a virtual
playback clock, reports ``playback.state`` like the HUD does, and counts underruns (a chunk that
arrives after the previous one finished playing, inside one reply). Received audio is written per
reply to --audio-dir so it can be listened to and checked by speech recognition.

Needs the ``websockets`` package (a test-tool dependency only, not part of the application).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
import wave
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import websockets

FRAME = 1024  # bytes: 512 samples of PCM16 at 16 kHz = 32 ms


def proc_stats(pid: int | None) -> dict[str, float] | None:
    if not pid:
        return None
    try:
        status = Path(f"/proc/{pid}/status").read_text()
        stat = Path(f"/proc/{pid}/stat").read_text().split(")")[1].split()
    except OSError:
        return None
    rss = next(int(line.split()[1]) for line in status.splitlines() if line.startswith("VmRSS"))
    hwm = next(int(line.split()[1]) for line in status.splitlines() if line.startswith("VmHWM"))
    ticks = int(stat[11]) + int(stat[12])
    return {"rss_mb": rss / 1024, "peak_rss_mb": hwm / 1024, "cpu_s": ticks / 100}


async def run_one(url: str, token: str, wav: Path, args: argparse.Namespace) -> dict[str, Any]:
    with wave.open(str(wav)) as w:
        assert w.getframerate() == 16000 and w.getnchannels() == 1 and w.getsampwidth() == 2
        pcm = w.readframes(w.getnframes())
    events: list[dict[str, Any]] = []
    t0 = time.perf_counter()
    now = lambda: time.perf_counter() - t0  # noqa: E731
    player = {"end": 0.0, "playing": False, "underruns": 0, "gaps_ms": [], "chunks": 0}
    replies: list[bytearray] = []
    rates: list[int] = []
    pending_meta: dict[str, Any] | None = None
    stop_flag = asyncio.Event()
    before = proc_stats(args.server_pid)

    async with websockets.connect(
        url, subprotocols=["vector.voice.v1", f"token.{token}"], max_size=2**24
    ) as ws:

        async def send(obj: dict[str, Any]) -> None:
            await ws.send(json.dumps(obj))

        async def stop_playing_later(end: float) -> None:
            await asyncio.sleep(max(0.0, end - now()))
            if player["playing"] and abs(player["end"] - end) < 1e-9:
                player["playing"] = False
                await send({"type": "playback.state", "playing": False})
                events.append({"t": now(), "type": "client.playback_end"})

        async def receiver() -> None:
            nonlocal pending_meta
            async for msg in ws:
                t = now()
                if isinstance(msg, bytes):
                    meta = pending_meta or {}
                    pending_meta = None
                    sr = int(meta.get("sample_rate", 44100))
                    dur = len(msg) / 2 / sr
                    if not replies or meta.get("seq") == 0:
                        replies.append(bytearray())
                        rates.append(sr)
                    replies[-1].extend(msg)
                    player["chunks"] += 1
                    if player["playing"] and t > player["end"] + 0.005 and meta.get("seq", 0) > 0:
                        player["underruns"] += 1
                        player["gaps_ms"].append(round((t - player["end"]) * 1000))
                    start = max(t, player["end"])
                    player["end"] = start + dur
                    events.append({"t": t, "type": "client.audio", "bytes": len(msg), "dur": dur})
                    if not player["playing"]:
                        player["playing"] = True
                        await send({"type": "playback.state", "playing": True})
                    asyncio.create_task(stop_playing_later(player["end"]))
                    continue
                ev = json.loads(msg)
                ev["t"] = t
                if ev["type"] == "chat.delta":
                    ev.pop("text", None)  # only its time is kept: Core's first token
                events.append(ev)
                if ev["type"] == "tts.chunk":
                    pending_meta = ev
                elif ev["type"] == "playback.stop":
                    ev["was_playing"] = player["playing"] and player["end"] > t
                    player["end"] = t
                    if player["playing"]:
                        player["playing"] = False
                        await send({"type": "playback.state", "playing": False})
                elif ev["type"] == "session.stopped":
                    stop_flag.set()
                    return

        recv = asyncio.create_task(receiver())
        await send(
            {"type": "session.start", "consent": {"microphone": True}, "wake_mode": args.wake}
        )
        while not any(e["type"] in ("ready", "voice.unavailable") for e in events):
            await asyncio.sleep(0.05)
        await send({"type": "mic.state", "on": True, "muted": False})
        start = time.perf_counter()
        for i in range(0, len(pcm) - FRAME + 1, FRAME):
            await ws.send(pcm[i : i + FRAME])
            target = start + (i // FRAME + 1) * 0.032
            await asyncio.sleep(max(0.0, target - time.perf_counter()))
        # let the last reply finish (speech + playback), then stop the session
        deadline = now() + args.tail_s
        while now() < deadline:
            states = [e for e in events if e["type"] == "voice.state"]
            idle = states and states[-1]["state"] in ("listening", "awaiting_wake")
            if idle and not player["playing"] and now() > player["end"] + 0.5:
                break
            await asyncio.sleep(0.1)
        await send({"type": "mic.state", "on": False})
        await send({"type": "session.stop"})
        await asyncio.wait_for(stop_flag.wait(), 10)
        recv.cancel()
    after = proc_stats(args.server_pid)

    if args.audio_dir:
        Path(args.audio_dir).mkdir(parents=True, exist_ok=True)
        for k, (buf, sr) in enumerate(zip(replies, rates, strict=True)):
            with wave.open(str(Path(args.audio_dir) / f"{wav.stem}-reply{k}.wav"), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(sr)
                w.writeframes(bytes(buf))
    return summarize(wav, events, player, before, after, len(pcm) / 32000)


def barge_detail(events: list[dict[str, Any]], stop: dict[str, Any]) -> dict[str, Any]:
    """How fast an interruption cut V.E.C.T.O.R. off, measured from the interrupting speech."""
    starts = [e["t"] for e in events if e["type"] == "vad.start" and e["t"] <= stop["t"]]
    onset = max(starts, default=None)
    return {
        "reason": stop.get("reason"),
        "while_audio_playing": stop.get("was_playing"),
        "vad_start_to_stop_ms": round(1000 * (stop["t"] - onset)) if onset is not None else None,
    }


def summarize(
    wav: Path,
    events: list[dict[str, Any]],
    player: dict[str, Any],
    before: dict[str, float] | None,
    after: dict[str, float] | None,
    audio_s: float,
) -> dict[str, Any]:
    turns = []
    last_end = None
    for e in events:
        if e["type"] == "vad.end":
            last_end = e["t"]
        if e["type"] == "stt.final":
            turns.append(
                {
                    "text": e["text"],
                    "language": e["language"],
                    "t_final": e["t"],
                    "decode_s": e["decode_s"],
                    "speech_end": last_end,
                }
            )
    for turn, nxt in zip(turns, turns[1:] + [None], strict=False):
        lim = nxt["t_final"] if nxt else float("inf")
        first = next(
            (
                e["t"]
                for e in events
                if e["type"] == "client.audio" and turn["t_final"] < e["t"] < lim
            ),
            None,
        )
        done = next(
            (
                e
                for e in events
                if e["type"] in ("chat.complete", "chat.cancelled", "chat.failed", "chat.blocked")
                and turn["t_final"] < e["t"] < lim
            ),
            None,
        )
        token = next(
            (e["t"] for e in events if e["type"] == "chat.delta" and turn["t_final"] < e["t"] < lim),
            None,
        )
        se = turn["speech_end"]
        # Core's own time (the model): with the mock provider this is a fixed 0.25 s per token.
        turn["transcript_to_core_first_token_s"] = round(token - turn["t_final"], 3) if token else None
        turn["core_s"] = round(done["t"] - turn["t_final"], 3) if done else None
        turn["core_done_to_first_audio_s"] = (
            round(first - done["t"], 3) if first and done and first > done["t"] else None
        )
        turn["speech_end_to_transcript_s"] = round(turn["t_final"] - se, 3) if se else None
        turn["speech_end_to_first_audio_s"] = round(first - se, 3) if first and se else None
        turn["core_outcome"] = done["type"] if done else None
        if first and turn["core_s"] is not None and se:
            # what the voice layer itself adds: everything except Core's (model) time
            turn["voice_overhead_s"] = round(first - se - turn["core_s"], 3)
    resources = None
    if before and after:
        resources = {
            "rss_mb_after": round(after["rss_mb"], 1),
            "peak_rss_mb": round(after["peak_rss_mb"], 1),
            "cpu_s": round(after["cpu_s"] - before["cpu_s"], 2),
            "cpu_per_audio_s": round((after["cpu_s"] - before["cpu_s"]) / audio_s, 3),
        }
    return {
        "scenario": wav.stem,
        "audio_s": round(audio_s, 2),
        "turns": turns,
        "vad_starts": sum(e["type"] == "vad.start" for e in events),
        "vad_ends": sum(e["type"] == "vad.end" for e in events),
        "discards": sum(e["type"] == "vad.discard" for e in events),
        "barge_ins": [e.get("reason") for e in events if e["type"] == "playback.stop"],
        "barge_in_detail": [barge_detail(events, e) for e in events if e["type"] == "playback.stop"],
        "wake": [e for e in events if e["type"] == "wake.detected"],
        "unavailable": [e for e in events if e["type"] == "voice.unavailable"],
        "errors": [e for e in events if e["type"] == "error"],
        "tts_chunks": player["chunks"],
        "underruns": player["underruns"],
        "underrun_gaps_ms": player["gaps_ms"],
        "synth_s": [e["synth_s"] for e in events if e["type"] == "tts.chunk"],
        "chunk_s": [e["duration_s"] for e in events if e["type"] == "tts.chunk"],
        "partials": sum(e["type"] == "stt.partial" for e in events),
        "resources": resources,
    }


async def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--url-file", required=True)
    ap.add_argument("--wav", action="append", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--audio-dir")
    ap.add_argument("--server-pid", type=int)
    ap.add_argument("--wake", action="store_true")
    ap.add_argument("--tail-s", type=float, default=40.0)
    args = ap.parse_args()
    hud = Path(args.url_file).read_text().strip()
    parts = urlsplit(hud)
    token = parts.fragment.split("token=", 1)[1]
    url = f"ws://{parts.netloc}/api/v1/voice"
    results = []
    for wav in args.wav:
        res = await run_one(url, token, wav, args)
        print(
            json.dumps(
                {k: res[k] for k in ("scenario", "vad_ends", "barge_ins", "underruns")}
                | {
                    "turns": [
                        (t["text"][:60], t["speech_end_to_first_audio_s"]) for t in res["turns"]
                    ]
                },
                ensure_ascii=False,
            ),
            flush=True,
        )
        results.append(res)
    args.out.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(main())
