"""A line or a radio between a device and VECTOR, and the receiver at its end."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from vector.telemetry.frames import Frame


class LinkSpec(BaseModel):
    """serial: bytes one after another, flipped bits. radio: whole packets, lost or late."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    kind: Literal["serial", "radio"] = "serial"
    baud: int = Field(115200, ge=300, le=12_000_000, description="serial: bits per second")
    bit_error: float = Field(0.0, ge=0, le=0.05, description="serial: share of flipped bits")
    loss: float = Field(0.0, ge=0, le=0.9, description="radio: share of lost packets")
    burst: float = Field(1.0, ge=1, le=200, description="radio: mean packets lost in a row")
    delay_ms: float = Field(5.0, ge=0, le=5000)
    jitter_ms: float = Field(0.0, ge=0, le=2000, description="radio: mean extra delay, random")


class Link:
    """Times in seconds. ``send`` gives what arrives and when, perhaps nothing."""

    #: frames a serial device keeps waiting before it drops one
    QUEUE = 3

    def __init__(self, spec: LinkSpec, seed: int = 1) -> None:
        self.spec = spec
        self.rng = random.Random(seed)  # noqa: S311 - a model
        self.free = 0.0
        self.dropped = 0
        self.lost = 0
        self.bad = False
        self._next = self._gap()

    def change(self, spec: LinkSpec) -> None:
        self.spec = spec
        self._next = self._gap()

    def _gap(self) -> int:
        """Good bits until the next flipped one."""
        p = self.spec.bit_error
        return int(math.log(1.0 - self.rng.random()) / math.log1p(-p)) if p > 0 else 1 << 60

    def _line(self, data: bytes) -> bytes:
        out = bytearray()
        for b in data:  # start bit, 8 data bits, stop bit
            keep = True
            while self._next < 10:
                if self._next in (0, 9):
                    keep = False  # start or stop bit broken: the receiver throws the byte away
                else:
                    b ^= 1 << (self._next - 1)
                self._next += 1 + self._gap()
            self._next -= 10
            if keep:
                out.append(b)
        return bytes(out)

    def send(self, t: float, data: bytes) -> tuple[float, bytes] | None:
        s = self.spec
        if s.kind == "serial":
            takes = len(data) * 10 / s.baud
            if self.free > t + self.QUEUE * takes:
                self.dropped += 1
                return None
            self.free = max(self.free, t) + takes
            return self.free + s.delay_ms / 1000, self._line(data)
        if s.loss:
            end = min(1.0, max(1 / s.burst, 0.0)) if s.burst > 1 / (1 - s.loss) else 1 - s.loss
            start = min(1.0, s.loss * end / (1 - s.loss))
            self.bad = self.rng.random() >= end if self.bad else self.rng.random() < start
        else:
            self.bad = False
        if self.bad:
            self.lost += 1
            return None
        late = self.rng.expovariate(1000 / s.jitter_ms) if s.jitter_ms else 0.0
        return t + s.delay_ms / 1000 + late, data


@dataclass
class Receiver:
    """Follows the count and the clock of a device: what is missing, how old the newest value is."""

    timeout_s: float = 0.25
    seen: int = 0
    missing: int = 0
    late: int = 0
    again: int = 0
    outages: int = 0
    longest_s: float = 0.0
    newest: Frame | None = None
    arrived: float | None = None
    _high: int | None = None
    _first: int = 0
    _time: int = 0
    _gone: set[int] = field(default_factory=set)
    _least: float | None = None

    def take(self, f: Frame, now: float) -> tuple[bool, float]:
        """(newest so far, seconds on the clock of the device since it started, wraps undone)."""
        if self._high is None:
            self._high = self._first = f.count
            self._time = f.t_us
            fresh, ahead = True, 1
        else:
            ahead = (f.count - self._high + 0x8000) % 0x10000 - 0x8000
            fresh = ahead > 0
        long = self._high + ahead if self.seen else f.count
        if fresh:
            if self.seen:
                self._gone.update(range(max(self._high + 1, long - 2000), long))
                self.missing += ahead - 1
                self._time += (f.t_us - self._time) % 0x100000000
            self._high = long
            t_us = self._time
            self.newest = f
        else:
            t_us = self._time - (self._time - f.t_us) % 0x100000000
            if long in self._gone:
                self._gone.discard(long)
                self.missing -= 1
            elif long < self._first:  # sent before the first one that came
                self._gone.update(range(long + 1, self._first))
                self.missing += self._first - long - 1
                self._first = long
            else:
                self.again += 1
                return False, t_us / 1e6
            self.late += 1
        if self.arrived is not None:
            quiet = now - self.arrived
            self.longest_s = max(self.longest_s, quiet)
            self.outages += quiet > self.timeout_s
        self.arrived = now
        self.seen += 1
        off = now - t_us / 1e6
        self._least = off if self._least is None else min(self._least, off)
        if len(self._gone) > 4000:
            self._gone = {n for n in self._gone if n > long - 2000}
        return fresh, t_us / 1e6

    def older_than_best_s(self, t_dev: float, now: float) -> float:
        """Delay above the shortest one seen; the clocks are not set to each other."""
        return max(0.0, now - t_dev - (self._least or 0.0))

    def stale(self, now: float) -> bool:
        return self.arrived is None or now - self.arrived > self.timeout_s

    @property
    def share(self) -> float:
        n = self.seen + self.missing
        return self.missing / n if n else 0.0
