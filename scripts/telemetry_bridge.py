#!/usr/bin/env python3
"""Pass the bytes of a device on a serial port (or a file) to the live telemetry view of the HUD.

    cd backend
    uv run python ../scripts/telemetry_bridge.py CODE /dev/ttyUSB0 --baud 115200 --firmware

CODE comes from "Connect a device" in the HUD: it works once, for ten minutes, for one device, and
only for sending readings. --firmware is for programs made by VECTOR's electronics lab; other
devices send frames as in docs/telemetry.md and are described
with --channels:

    --channels "speed rpm 0 6000, temperature °C -40 200"

Linux and macOS, standard library plus websockets (part of VECTOR). No data is written to the port,
but opening one sets its control lines: some boards (Arduino Uno, many ESP32 boards) start their
program again."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import stat
import sys
import termios


def channels(text: str) -> list[dict[str, object]]:
    out: list[dict[str, object]] = []
    for item in text.split(","):
        words = item.split()
        if len(words) < 3:
            sys.exit(f"a channel needs a name, a unit and a range: {item.strip()!r}")
        low, high = float(words[-2]), float(words[-1])
        unit = words[-3] if len(words) > 3 else ""
        name = " ".join(words[:-3] if len(words) > 3 else words[:-2])
        out.append({"name": name, "unit": unit, "low": low, "high": high})
    return out


def open_port(path: str, baud: int) -> tuple[int, bool]:
    fd = os.open(path, os.O_RDONLY | os.O_NOCTTY)
    if not stat.S_ISCHR(os.fstat(fd).st_mode) or not os.isatty(fd):
        return fd, False
    speed = getattr(termios, f"B{baud}", None)
    if speed is None:
        sys.exit(f"this computer has no serial speed of {baud}")
    a = termios.tcgetattr(fd)
    a[0] = a[1] = a[3] = 0  # raw: no echo, no line ends, no signals
    a[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
    a[4] = a[5] = speed
    a[6][termios.VMIN], a[6][termios.VTIME] = 1, 0
    termios.tcsetattr(fd, termios.TCSANOW, a)
    termios.tcflush(fd, termios.TCIFLUSH)
    return fd, True


async def main() -> None:
    p = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    p.add_argument("code")
    p.add_argument("port", help="serial port, or a file with recorded bytes")
    p.add_argument("--baud", type=int, default=115200)
    p.add_argument("--firmware", action="store_true")
    p.add_argument("--channels", type=channels, default=[])
    p.add_argument("--url", default="ws://127.0.0.1:8765/api/v1/telemetry/device")
    a = p.parse_args()
    if not a.firmware and not a.channels:
        p.error("say what the device sends: --firmware or --channels")
    try:
        from websockets.asyncio.client import connect
        from websockets.exceptions import ConnectionClosed, WebSocketException
        from websockets.typing import Subprotocol
    except ImportError:
        sys.exit("run it with VECTOR's own Python: cd backend && uv run python ../scripts/...")
    fd, serial = open_port(a.port, a.baud)
    loop = asyncio.get_running_loop()
    hello = {"format": "firmware"} if a.firmware else {"format": "frames", "channels": a.channels}
    kinds = [Subprotocol("vector.telemetry.device.v1"), Subprotocol(f"code.{a.code}")]
    try:
        async with connect(a.url, subprotocols=kinds, proxy=None) as ws:
            await ws.send(json.dumps(hello))
            print("connected; Ctrl+C ends it")
            while True:
                data = await loop.run_in_executor(None, os.read, fd, 512 if serial else 48)
                if not data:
                    break
                await ws.send(data)
                if not serial:  # a file: about the speed of the line
                    await asyncio.sleep(len(data) * 10 / a.baud)
    except ConnectionClosed as exc:
        print(f"VECTOR closed the connection: {exc.reason if hasattr(exc, 'reason') else exc}")
    except (OSError, WebSocketException) as exc:
        sys.exit(f"no connection: {exc} (is the code still good?)")


if __name__ == "__main__":
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(main())
