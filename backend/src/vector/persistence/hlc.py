"""Hybrid logical clock (Kulkarni et al.) for ordering op-log entries across devices.

Timestamps are encoded as fixed-width strings so lexicographic order equals causal order,
which works identically in SQLite and PostgreSQL text columns:
``<physical ms, 13 digits>-<counter, 6 digits>-<device id>``.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

_MAX_COUNTER = 999_999


def encode(physical_ms: int, counter: int, device_id: str) -> str:
    return f"{physical_ms:013d}-{counter:06d}-{device_id}"


def decode(value: str) -> tuple[int, int, str]:
    physical, counter, device = value.split("-", 2)
    return int(physical), int(counter), device


class HybridClock:
    def __init__(self, device_id: str, now_ms: Callable[[], int] | None = None) -> None:
        if not device_id or "-" in device_id:
            raise ValueError("device_id must be non-empty and contain no '-'")
        self.device_id = device_id
        self._now = now_ms or (lambda: time.time_ns() // 1_000_000)
        self._physical = 0
        self._counter = 0
        self._lock = threading.Lock()

    def now(self) -> str:
        """Timestamp for a local event; strictly greater than every earlier one."""
        with self._lock:
            wall = self._now()
            if wall > self._physical:
                self._physical, self._counter = wall, 0
            else:
                self._counter += 1
                if self._counter > _MAX_COUNTER:  # pragma: no cover - >1M events in one ms
                    self._physical, self._counter = self._physical + 1, 0
            return encode(self._physical, self._counter, self.device_id)

    def observe(self, remote: str) -> None:
        """Merge a timestamp received from another device (used by the future sync engine)."""
        r_physical, r_counter, _ = decode(remote)
        with self._lock:
            wall = self._now()
            top = max(wall, self._physical, r_physical)
            if top == self._physical == r_physical:
                self._counter = max(self._counter, r_counter) + 1
            elif top == self._physical:
                self._counter += 1
            elif top == r_physical:
                self._counter = r_counter + 1
            else:
                self._counter = 0
            self._physical = top
