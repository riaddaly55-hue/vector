"""Simulated devices: a motor on a test stand, and a head with a machine to look at."""

from __future__ import annotations

import math
import random

from vector.telemetry.frames import Channel

BENCH = [
    Channel("speed", "rpm", 0, 6000), Channel("torque", "N·m", -5, 5),
    Channel("current", "A", -40, 40), Channel("voltage", "V", 0, 60),
    Channel("winding", "°C", -40, 200), Channel("vibration", "mm/s", 0, 50),
]  # fmt: skip
HEAD = [
    Channel("yaw", "°", -90, 90), Channel("pitch", "°", -60, 60),
    Channel("yaw rate", "°/s", -500, 500), Channel("pitch rate", "°/s", -500, 500),
    Channel("speed", "rpm", 0, 6000), Channel("winding", "°C", -40, 200),
]  # fmt: skip
#: state bits of a frame
SENSOR_BROKEN, TOO_HOT = 1, 2


class Bench:
    """Brushed motor with its load: 48 V supply, speed control, winding that warms up."""

    chans = BENCH
    KT, R, J = 0.08, 0.35, 4e-4

    def __init__(self, seed: int = 1) -> None:
        self.rng = random.Random(seed)  # noqa: S311 - a model
        self.t, self.w, self.sum, self.temp = 0.0, 0.0, 0.0, 25.0
        self.load, self.target, self.fault = 0.8, 3000.0, "none"
        self.amps = self.volts = 0.0

    def step(self, dt: float) -> None:
        n = max(1, math.ceil(dt / 5e-4))
        h = dt / n
        r = self.R * (1 + 0.0039 * (self.temp - 25))
        for _ in range(n):
            err = self.target * math.pi / 30 - self.w
            u = 0.06 * err + self.sum
            self.volts = min(48.0, max(0.0, u))
            if u == self.volts:
                self.sum += 0.9 * err * h
            self.amps = min(35.0, max(-35.0, (self.volts - self.KT * self.w) / r))
            drag = self.load * (1 if self.w > 1 else 0) + 2e-4 * self.w
            self.w = max(0.0, self.w + (self.KT * self.amps - drag) / self.J * h)
        cool = 0.05 if self.fault == "cooling" else 1.0
        self.temp += (self.amps**2 * r - (self.temp - 25) / 0.9 * cool) / 60 * dt * 5
        self.t += dt

    def read(self) -> tuple[list[float | None], int]:
        g = self.rng.gauss
        rpm = self.w * 30 / math.pi
        shake = 1.2 + 2.5 * (rpm / 3000) ** 2 * (3.5 if self.fault == "bearing" else 1)
        torque = self.KT * self.amps
        hot: float | None = None if self.fault == "sensor" else self.temp + g(0, 0.15)
        out: list[float | None] = [max(0.0, rpm + g(0, 4)), torque + g(0, 0.01),
                                    self.amps + g(0, 0.08),
               max(0.0, self.volts + g(0, 0.03)), hot, abs(shake * (1 + g(0, 0.06)))]  # fmt: skip
        # without its sensor the device cannot know that it is hot
        return out, SENSOR_BROKEN if hot is None else TOO_HOT if hot > 130 else 0


class Head:
    """Someone looks around at a machine; the machine is a bench of its own."""

    chans = HEAD
    #: degrees, hertz and start of every part of the motion
    YAW = ((14.0, 0.21, 0.0), (6.0, 0.63, 1.1), (1.5, 1.7, 2.0))
    PITCH = ((5.0, 0.17, 0.4), (2.0, 0.71, 2.2))

    def __init__(self, seed: int = 1) -> None:
        self.bench, self.t = Bench(seed), 0.0

    @staticmethod
    def at(parts: tuple[tuple[float, float, float], ...], t: float) -> tuple[float, float]:
        w = 2 * math.pi
        return (
            sum(a * math.sin(w * f * t + p) for a, f, p in parts),
            sum(a * w * f * math.cos(w * f * t + p) for a, f, p in parts),
        )

    def step(self, dt: float) -> None:
        self.t += dt
        self.bench.step(dt)

    def read(self) -> tuple[list[float | None], int]:
        (y, dy), (p, dp) = self.at(self.YAW, self.t), self.at(self.PITCH, self.t)
        v, state = self.bench.read()
        return [y, p, dy, dp, v[0], v[4]], state
