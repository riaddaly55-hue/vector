"""Live resource metrics for the HUD, read from Linux ``/proc`` (no psutil).

CPU utilisation is the busy share of jiffies between two consecutive samples, so the
first call after start-up returns ``None``. GPU utilisation has no portable source on
the reference hardware (Chromebook iGPU), so it is reported as ``None`` rather than
guessed.
"""

from __future__ import annotations

import os
import threading
from collections import deque
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

_PROC = Path("/proc")


@dataclass(frozen=True)
class Metrics:
    cpu_percent: float | None
    mem_percent: float | None
    gpu_percent: float | None
    load_percent: float | None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _read_cpu_times(proc: Path) -> tuple[int, int] | None:
    """Return (busy, total) jiffies from the aggregate ``cpu`` line."""
    try:
        first = (proc / "stat").read_text().splitlines()[0].split()
    except (OSError, IndexError):
        return None
    if not first or first[0] != "cpu":
        return None
    try:
        values = [int(v) for v in first[1:9]]
    except ValueError:
        return None
    idle = values[3] + (values[4] if len(values) > 4 else 0)  # idle + iowait
    total = sum(values)
    return total - idle, total


def _mem_percent(proc: Path) -> float | None:
    info: dict[str, int] = {}
    try:
        for line in (proc / "meminfo").read_text().splitlines():
            key, _, rest = line.partition(":")
            parts = rest.split()
            if parts and parts[0].isdigit():
                info[key] = int(parts[0])
    except OSError:
        return None
    total, avail = info.get("MemTotal"), info.get("MemAvailable")
    if not total or avail is None:
        return None
    return round((total - avail) / total * 100, 1)


def _load_percent() -> float | None:
    try:
        one_min = os.getloadavg()[0]
    except (OSError, AttributeError):
        return None
    return round(min(100.0, one_min / (os.cpu_count() or 1) * 100), 1)


class MetricsSampler:
    """Samples on demand; ``record()`` keeps a short history for the HUD activity chart."""

    def __init__(self, proc: Path = _PROC, history: int = 30) -> None:
        self._proc = proc
        self._lock = threading.Lock()
        self._last = _read_cpu_times(proc)
        self._history: deque[Metrics] = deque(maxlen=history)

    def record(self) -> Metrics:
        m = self.sample()
        with self._lock:
            self._history.append(m)
        return m

    def latest(self) -> Metrics:
        with self._lock:
            if self._history:
                return self._history[-1]
        return self.record()

    def cpu_history(self) -> list[float | None]:
        with self._lock:
            return [m.cpu_percent for m in self._history]

    def sample(self) -> Metrics:
        current = _read_cpu_times(self._proc)
        cpu = None
        with self._lock:
            if current and self._last:
                busy = current[0] - self._last[0]
                total = current[1] - self._last[1]
                if total > 0:
                    cpu = round(max(0.0, min(100.0, busy / total * 100)), 1)
            if current:
                self._last = current
        return Metrics(
            cpu_percent=cpu,
            mem_percent=_mem_percent(self._proc),
            gpu_percent=None,
            load_percent=_load_percent(),
        )
