"""How long one calculation may run and how much it may hold.

A thread cannot be stopped from outside, so every calculation checks its own limit: the long loops
call ``check``."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager

MOST = 40_000  # postures in one array; a motion of 200 s has 20 000
_now = threading.local()


class TooLong(ValueError):
    pass


@contextmanager
def limit(seconds: float, stopped: Callable[[], bool] = lambda: False) -> Iterator[None]:
    """Everything this thread calculates inside ends with ``TooLong`` after ``seconds``."""
    old = getattr(_now, "limit", None)
    _now.limit = (time.monotonic() + seconds, stopped)
    try:
        yield
    finally:
        _now.limit = old


def check() -> None:
    now = getattr(_now, "limit", None)
    if now is None:
        return
    t = time.monotonic()
    if t > now[0]:
        raise TooLong(
            "the calculation took too long: use a smaller or simpler problem; where very fast and "
            "very slow changes meet, a smaller fast rate often gives the same result"
        )
    if now[1]():
        raise TooLong("the calculation was cancelled")
    if t > getattr(_now, "rest", 0.0):
        # let the other threads work: without this each step of a request waits milliseconds for
        # its turn, and stopping a calculation took many seconds
        time.sleep(5e-5)
        _now.rest = time.monotonic() + 2e-3


def count(n: float, what: str) -> int:
    """``n`` as a whole number, refused when it is too large to hold."""
    if not n <= MOST:
        raise ValueError(f"{what} is too long to calculate: it needs {n:.3g} steps")
    return int(n)
