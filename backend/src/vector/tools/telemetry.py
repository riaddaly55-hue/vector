"""Telemetry tools (``vector.telemetry``; Directive #4: 9 and 13): whether a link carries the data,
and whether a tag on a wearable display stays on the thing it names. Pure computation (R0,
``telemetry.model``). The live feed is a WebSocket of its own. Methods: docs/telemetry.md."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from vector.telemetry.link import LinkSpec
from vector.telemetry.study import study, tags
from vector.tools.base import Args, Tool, ToolContext, define
from vector.tools.models import Limits
from vector.tools.sensing import Model, Num, SensorOut, _f, _health, _sources, handler

CAP = "telemetry.model"
NOTE = "Simulated link, not a measured one."


class _Way(Args):
    kind: Literal["serial", "radio"] = Field(
        "serial", description="serial: a cable, bytes in a row; radio: whole packets, lost or late"
    )
    baud: int = Field(115200, ge=300, le=12_000_000, description="serial: bits per second")
    bit_error: Num = _f(0, 0.05, 0.0, "serial: share of flipped bits, for example 1e-5")
    loss: Num = _f(0, 0.9, 0.0, "radio: share of lost packets")
    burst: Num = _f(1, 200, 1.0, "radio: mean count of packets lost in a row")
    delay_ms: Num = _f(0, 5000, 5.0, "fixed delay")
    jitter_ms: Num = _f(0, 2000, 0.0, "radio: mean random extra delay")
    rate_hz: Num = _f(0.1, 2000, 100.0, "frames per second")

    def way(self) -> LinkSpec:
        return LinkSpec.model_validate({k: getattr(self, k) for k in LinkSpec.model_fields})


class LinkArgs(_Way):
    channels: int = Field(8, ge=1, le=32, description="values in every frame, 2 bytes each")
    seconds: Num = _f(1, 3600, 60.0)
    buffer_ms: Num = _f(0, 10_000, 50.0, "how long the receiver waits before it uses a value")
    timeout_ms: Num = _f(1, 60_000, 200.0, "no data for this long counts as an outage")
    seed: int = Field(1, ge=1, le=100_000)


def _link(a: LinkArgs) -> tuple[dict[str, Any], str]:
    d = study(a.way(), a.channels, a.rate_hz, a.seconds, a.buffer_ms, a.timeout_ms, seed=a.seed)
    bad = [c for c in d["checks"] if c["status"] != "passed"]
    text = (
        f"{a.channels} channels {a.rate_hz:g} times a second: {d['frame_bytes']} bytes a frame, "
        f"{d['bits_per_s']:.4g} bit/s"
        + (f", line busy {d['load']:.0%}" if d["load"] is not None else "")
        + f". {d['useful']:.2%} of the frames came in time, half within {d['delay_ms']['p50']:.3g} "
        f"ms and 99 % within {d['delay_ms']['p99']:.3g} ms. "
    )
    if d["load"] is not None and d["load"] > 0.8:
        text += f"At {a.baud} baud send at most {d['rate_most_hz']:.3g} times a second. "
    text += "NOT met: " + "; ".join(c["detail"] for c in bad) + "." if bad else "All checks passed."
    return d, text


class DisplayArgs(_Way):
    """A tag on a head-worn display follows the head angles that come over the link."""

    show_hz: Num = _f(10, 240, 60.0, "pictures per second")
    show_ms: Num = _f(0, 200, 12.0, "from drawing to light in the eye")
    ahead: bool = Field(True, description="draw for where the head will be, from its turning rate")
    fov_deg: Num = _f(5, 120, 30.0, "width of the picture")
    pixels: int = Field(1280, ge=100, le=8000, description="width of the picture")
    allowed_deg: Num = _f(0.01, 10, 0.5, "how far the tag may be off, 95 % of the time")
    seconds: Num = _f(5, 120, 30.0)
    seed: int = Field(1, ge=1, le=100_000)


def _display(a: DisplayArgs) -> tuple[dict[str, Any], str]:
    d = tags(a.way(), a.rate_hz, a.show_hz, a.show_ms, a.ahead, a.seconds, a.fov_deg, a.pixels,
             a.allowed_deg, a.seed)  # fmt: skip
    ok = d["checks"][0]["status"] == "passed"
    return d, (
        f"The picture is {d['delay_ms']:.3g} ms old. 95 % of the time the tag is within "
        f"{d['plain_p95_deg']:.2f}° of its place, with prediction within {d['ahead_p95_deg']:.2f}° "
        f"({d['p95_px']:.0f} pixels as chosen): "
        + ("within" if ok else "NOT within")
        + f" the {a.allowed_deg:g}° allowed. The head moves as in a calm look around."
    )


_TOOLS: list[tuple[str, str, str, type[Args], Model, float]] = [
    ("link", "Telemetry link",
     "Whether a cable or radio link carries sensor data: bytes and load, lost, damaged and late "
     "frames, delay, outages, clock drift, against theory.", LinkArgs, _link, 60.0),
    ("display", "Wearable display fed by telemetry",
     "How far a tag on a head-worn display is from the thing it names, with the delay of the link "
     "and the display, with and without prediction.", DisplayArgs, _display, 60.0),
]  # fmt: skip

#: arguments of each tool, for the REST route
ARGS: dict[str, type[Args]] = {key: args for key, _, _, args, _, _ in _TOOLS}


def _scope(_a: Any, _ctx: ToolContext) -> list[tuple[str, str | None]]:
    return [(CAP, None)]


def telemetry_tools() -> list[Tool]:
    return [
        Tool(
            define(
                id=f"telemetry.{key}",
                name=name,
                category="engineering",
                description=description,
                input_model=args,
                output_model=SensorOut,
                capabilities=(CAP,),
                risk=0,
                side_effect="none",
                status="implemented",
                timeout_s=limit,
                version="0.1.0",
                limits=Limits(max_output_bytes=1_000_000),
                documentation="Pure computation; methods, checks, limits in docs/telemetry.md.",
            ),
            args,
            SensorOut,
            handler(f"telemetry.{key}", fn, limit, NOTE),
            _scope,
            _sources,
            _health,
        )
        for key, name, description, args, fn, limit in _TOOLS
    ]
