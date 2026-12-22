"""Measure the digital-twin WebSocket: command -> acknowledging telemetry latency, frame rate.

Runs a real uvicorn server (default port 8791, never the try server's 8765) on a throw-away data
directory, opens /api/v1/twin/ws with the token subprotocol, loads a preset, starts real-time
running at 50 Hz and sends ``set_target`` commands at a fixed interval. For each command it records
the time until the first telemetry frame whose ``ack`` list carries the command id. Each command
is answered by its own telemetry frame, so the stream rate is reported twice: every frame, and the
periodic 50 Hz frames alone (no ack). The token stays
in memory and is never printed.

    cd backend && uv run python ../scripts/eval/twin_latency.py --preset robot_arm --commands 300
"""

from __future__ import annotations

import argparse
import asyncio
import itertools
import json
import statistics
import tempfile
import threading
import time
from pathlib import Path
from typing import Any


def _pct(xs: list[float], p: float) -> float:
    s = sorted(xs)
    return s[min(len(s) - 1, max(0, round(p / 100 * (len(s) - 1))))]


async def _measure(
    port: int, token: str, preset: str, commands: int, interval_s: float
) -> dict[str, Any]:
    import websockets

    url = f"ws://127.0.0.1:{port}/api/v1/twin/ws"
    t_open = time.perf_counter()
    async with websockets.connect(
        url, subprotocols=["vector.twin.v1", f"token.{token}"], max_size=2**22
    ) as ws:  # type: ignore[list-item]
        ready = json.loads(await ws.recv())
        assert ready["type"] == "ready", ready
        t_ready = time.perf_counter() - t_open
        t0 = time.perf_counter()
        await ws.send(json.dumps({"cmd": "load", "preset": preset, "id": 0}))
        while True:
            ev = json.loads(await ws.recv())
            if ev["type"] == "loaded":
                break
            if ev["type"] == "error":
                raise RuntimeError(ev)
        t_load = time.perf_counter() - t0
        actuated = [a for a in ev["actuators"] if a["kind"] != "motor"] or ev["actuators"]
        joint = actuated[0]["joint"] if actuated else None  # unactuated model: get_state instead
        await ws.send(json.dumps({"cmd": "run", "rate_hz": 50, "id": 1}))

        sent: dict[int, float] = {}
        lat: list[float] = []
        frames: list[float] = []
        periodic: list[float] = []
        lag_frames = 0
        done = asyncio.Event()

        async def reader() -> None:
            nonlocal lag_frames
            while not done.is_set():
                ev = json.loads(await ws.recv())
                now = time.perf_counter()
                if ev["type"] != "telemetry":
                    continue
                frames.append(now)
                if not ev.get("ack"):
                    periodic.append(now)
                lag_frames += bool(ev.get("lag"))
                for cid in ev.get("ack", []):
                    if cid in sent:
                        lat.append((now - sent.pop(cid)) * 1000)
                if len(lat) >= commands and not sent:
                    done.set()

        task = asyncio.create_task(reader())
        for k in range(commands):
            cid = 100 + k
            value = 20.0 * ((k % 10) / 10.0)
            sent[cid] = time.perf_counter()
            cmd: dict[str, Any] = (
                {"cmd": "set_target", "joint": joint, "value": value}
                if joint
                else {"cmd": "get_state"}
            )
            await ws.send(json.dumps({**cmd, "id": cid}))
            await asyncio.sleep(interval_s)
        try:
            await asyncio.wait_for(done.wait(), timeout=10)
        finally:
            task.cancel()
        await ws.send(json.dumps({"cmd": "pause", "id": 2}))

    span = frames[-1] - frames[0]
    gaps = [(b - a) * 1000 for a, b in itertools.pairwise(periodic)]
    all_gaps = [(b - a) * 1000 for a, b in itertools.pairwise(frames)]
    pspan = periodic[-1] - periodic[0]
    return {
        "preset": preset,
        "commands": commands,
        "acknowledged": len(lat),
        "interval_ms": interval_s * 1000,
        "latency_ms": {
            "p50": round(_pct(lat, 50), 3),
            "p95": round(_pct(lat, 95), 3),
            "p99": round(_pct(lat, 99), 3),
            "max": round(max(lat), 3),
            "mean": round(statistics.fmean(lat), 3),
        },
        "telemetry": {
            "frames": len(frames),
            "seconds": round(span, 3),
            "rate_hz_all": round((len(frames) - 1) / span, 2),
            "rate_hz_periodic": round((len(periodic) - 1) / pspan, 2),
            "periodic_gap_p50_ms": round(_pct(gaps, 50), 3),
            "periodic_gap_p95_ms": round(_pct(gaps, 95), 3),
            "periodic_gap_max_ms": round(max(gaps), 3),
            "any_frame_gap_max_ms": round(max(all_gaps), 3),
            "lag_frames": lag_frames,
        },
        "session_ready_s": round(t_ready, 3),
        "load_s": round(t_load, 3),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8791)
    ap.add_argument("--preset", default="robot_arm")
    ap.add_argument("--commands", type=int, default=300)
    ap.add_argument("--interval-ms", type=float, default=20.0)
    a = ap.parse_args()
    if a.port == 8765:
        raise SystemExit("port 8765 belongs to the try server; use another port")

    import uvicorn

    from vector.api.app import build_context, create_app
    from vector.kernel.config import load_settings

    with tempfile.TemporaryDirectory() as tmp:
        settings = load_settings(
            profile="test",
            data_dir=str(Path(tmp) / "data"),
            frontend_dist=str(Path(tmp) / "nodist"),
        )
        ctx = build_context(settings)
        server = uvicorn.Server(
            uvicorn.Config(
                create_app(settings, ctx), host="127.0.0.1", port=a.port, log_level="warning"
            )
        )
        th = threading.Thread(target=server.run, daemon=True)
        th.start()
        while not server.started:
            if not th.is_alive():
                raise SystemExit(f"the server did not start on port {a.port} (port in use?)")
            time.sleep(0.05)
        try:
            out = asyncio.run(
                _measure(a.port, ctx.token, a.preset, a.commands, a.interval_ms / 1000)
            )
        finally:
            server.should_exit = True
            th.join(timeout=10)
            ctx.close()
    import platform

    out["host"] = {
        "python": platform.python_version(),
        "machine": platform.machine(),
        "cpus": __import__("os").cpu_count(),
    }
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
