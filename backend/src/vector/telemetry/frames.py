"""The frame: AA 55 | length | source | count (2) | time µs (4) | state | 2 bytes a channel | CRC.

Little endian; length counts everything from ``source`` to the last channel. A channel is its
range cut into 65 534 steps; 0xFFFF says "no value". CRC-16/CCITT-FALSE over all after AA 55."""

from __future__ import annotations

import binascii
import math
import re
import struct
from dataclasses import dataclass, field, replace

SYNC = b"\xaa\x55"
STEPS = 65534
NONE = 0xFFFF
HEAD = 8  # source, count, time, state
EXTRA = 5  # sync, length, checksum
MOST = 32
NAME = re.compile(r"[A-Za-z][A-Za-z0-9 _.-]{0,23}\Z")
UNIT = re.compile(r"[A-Za-z0-9°%µΩ/²³·. -]{0,10}\Z")


class TelemetryError(ValueError):
    pass


@dataclass(frozen=True)
class Channel:
    name: str
    unit: str
    low: float
    high: float

    def __post_init__(self) -> None:
        if not NAME.match(self.name) or not UNIT.match(self.unit):
            raise TelemetryError("a channel needs a plain name (24 letters) and unit (10)")
        if not (math.isfinite(self.low) and math.isfinite(self.high) and self.low < self.high):
            raise TelemetryError(f"{self.name}: the range must go from a lower to a higher number")
        if max(abs(self.low), abs(self.high)) > 1e12:
            raise TelemetryError(f"{self.name}: the range is too large")

    @property
    def step(self) -> float:
        return (self.high - self.low) / STEPS

    def pack(self, x: float | None) -> int:
        if x is None or not math.isfinite(x):
            return NONE
        return min(STEPS, max(0, round((x - self.low) / self.step)))

    def unpack(self, n: int) -> float | None:
        return None if n == NONE else self.low + n * self.step


def crc16(data: bytes) -> int:
    return binascii.crc_hqx(data, 0xFFFF)


def size(channels: int) -> int:
    return EXTRA + HEAD + 2 * channels


def encode(chans: list[Channel], source: int, count: int, t_us: int, state: int,
           values: list[float | None]) -> bytes:  # fmt: skip
    if len(values) != len(chans) or not 1 <= len(chans) <= MOST:
        raise TelemetryError(f"1 to {MOST} channels, one value for each")
    body = struct.pack("<BHIB", source & 255, count & 0xFFFF, t_us & 0xFFFFFFFF, state & 255)
    body += b"".join(struct.pack("<H", c.pack(v)) for c, v in zip(chans, values, strict=True))
    data = bytes([len(body)]) + body
    return SYNC + data + struct.pack("<H", crc16(data))


@dataclass(frozen=True)
class Frame:
    source: int
    count: int
    t_us: int
    state: int
    values: list[float | None]


@dataclass
class Decoder:
    """Finds good frames in a stream cut anywhere; a damaged frame costs itself, not the next."""

    chans: list[Channel]
    good: int = 0
    damaged: int = 0
    stray: int = 0
    _held: bytearray = field(default_factory=bytearray)

    def feed(self, data: bytes) -> list[Frame]:
        out: list[Frame] = []
        b, want = self._held, HEAD + 2 * len(self.chans)
        b += data
        i = 0
        while len(b) - i >= 3:
            if b[i] != SYNC[0] or b[i + 1] != SYNC[1] or b[i + 2] != want:
                i += 1
                self.stray += 1
                continue
            end = i + 3 + want + 2
            if len(b) < end:
                break
            if crc16(bytes(b[i + 2 : end - 2])) != b[end - 2] | b[end - 1] << 8:
                self.damaged += 1
                self.stray += 1
                i += 1
                continue
            s, n, t, state = struct.unpack_from("<BHIB", b, i + 3)
            raw = struct.unpack_from(f"<{len(self.chans)}H", b, i + 3 + HEAD)
            vals = [c.unpack(x) for c, x in zip(self.chans, raw, strict=True)]
            out.append(Frame(s, n, t, state, vals))
            self.good += 1
            i = end
        del b[:i]
        return out


class FirmwareDecoder:
    """The 12-byte frames of a program made by ``forge.firmware``: reading and output in percent.
    They carry no time, so the time they come stands for it; frames
    that come in one piece are spread over the time since the piece before."""

    LONG = 12

    def __init__(self) -> None:
        self.chans = [Channel("reading", "", -1e6, 1e6), Channel("output", "%", 0, 100)]
        self.good = self.damaged = self.stray = 0
        self._held, self._count = bytearray(), -1
        self._before = -1.0

    def feed(self, data: bytes, now: float = 0.0) -> list[Frame]:
        out: list[Frame] = []
        b = self._held
        b += data
        i = 0
        while len(b) - i >= 2:
            if b[i] != SYNC[0] or b[i + 1] != SYNC[1]:
                i += 1
                self.stray += 1
                continue
            if len(b) - i < self.LONG:
                break
            if crc16(bytes(b[i + 2 : i + 10])) != b[i + 10] | b[i + 11] << 8:
                self.damaged += 1
                self.stray += 1
                i += 1
                continue
            n, state, y, u = struct.unpack_from("<BBfH", b, i + 2)
            # one byte counts to 255; carry it on
            self._count = n if self._count < 0 else self._count + ((n - self._count) & 255 or 256)
            vals = [y if math.isfinite(y) else None, u / 100]
            out.append(Frame(0, self._count & 0xFFFF, round(now * 1e6) & 0xFFFFFFFF, state, vals))
            self.good += 1
            i += self.LONG
        del b[:i]
        if len(out) > 1 and self._before >= 0:
            since, n = min(0.5, now - self._before), len(out)
            out = [
                replace(f, t_us=round((now - since * (1 - k / n)) * 1e6) & 0xFFFFFFFF)
                for k, f in enumerate(out, 1)
            ]
        if out:
            self._before = now
        return out
