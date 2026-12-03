"""In-process typed event bus.

Events are the system's single source of truth for observable state; the HUD is a
projection of this stream (delivered over WebSocket).

Threading model: ``emit`` must be called from the event-loop thread (or from sync
code with no loop). Cross-thread producers must use ``loop.call_soon_threadsafe``.
"""

from __future__ import annotations

import asyncio
import logging
import re
import uuid
from collections import deque
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field, field_validator

log = logging.getLogger(__name__)

_TOPIC = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*$")


class Event(BaseModel):
    """Wire-format event. ``topic`` is dot-separated, e.g. ``guardian.decision``."""

    model_config = {"frozen": True}

    id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    topic: str
    ts: datetime = Field(default_factory=lambda: datetime.now(UTC))
    source: str = "system"
    payload: dict[str, Any] = Field(default_factory=dict)

    @field_validator("topic")
    @classmethod
    def _valid_topic(cls, value: str) -> str:
        if not _TOPIC.match(value):
            raise ValueError(f"invalid topic {value!r}")
        return value


def topic_matches(pattern: str, topic: str) -> bool:
    """``*`` matches everything; ``a.b`` matches ``a.b`` and ``a.b.*``."""
    return pattern == "*" or topic == pattern or topic.startswith(pattern + ".")


Handler = Callable[[Event], None]


class Subscription:
    """An async queue of events for one consumer (e.g. one WebSocket)."""

    def __init__(self, bus: EventBus, pattern: str, maxsize: int) -> None:
        self._bus = bus
        self.pattern = pattern
        self.queue: asyncio.Queue[Event] = asyncio.Queue(maxsize=maxsize)
        self.dropped = 0

    def offer(self, event: Event) -> None:
        if self.queue.full():
            # Slow consumer: drop oldest so the newest state always arrives.
            self.queue.get_nowait()
            self.dropped += 1
        self.queue.put_nowait(event)

    async def get(self) -> Event:
        return await self.queue.get()

    def close(self) -> None:
        self._bus.unsubscribe(self)


class EventBus:
    def __init__(self, history_size: int = 256) -> None:
        self._handlers: list[tuple[str, Handler]] = []
        self._subscriptions: list[Subscription] = []
        self._history: deque[Event] = deque(maxlen=history_size)

    def on(self, pattern: str, handler: Handler) -> Callable[[], None]:
        """Register a synchronous handler; returns an unregister function."""
        entry = (pattern, handler)
        self._handlers.append(entry)
        return lambda: self._handlers.remove(entry) if entry in self._handlers else None

    def subscribe(self, pattern: str = "*", maxsize: int = 100) -> Subscription:
        sub = Subscription(self, pattern, maxsize)
        self._subscriptions.append(sub)
        return sub

    def unsubscribe(self, sub: Subscription) -> None:
        if sub in self._subscriptions:
            self._subscriptions.remove(sub)

    def emit(
        self, topic: str, payload: dict[str, Any] | None = None, source: str = "system"
    ) -> Event:
        event = Event(topic=topic, payload=payload or {}, source=source)
        self.publish(event)
        return event

    def publish(self, event: Event) -> None:
        self._history.append(event)
        for pattern, handler in list(self._handlers):
            if topic_matches(pattern, event.topic):
                try:
                    handler(event)
                except Exception:  # a faulty handler must never break the publisher
                    log.exception("event handler failed", extra={"topic": event.topic})
        for sub in list(self._subscriptions):
            if topic_matches(sub.pattern, event.topic):
                sub.offer(event)

    def history(self, pattern: str = "*", limit: int = 50) -> list[Event]:
        items = [e for e in self._history if topic_matches(pattern, e.topic)]
        return items[-limit:]

    @property
    def subscriber_count(self) -> int:
        return len(self._subscriptions)
