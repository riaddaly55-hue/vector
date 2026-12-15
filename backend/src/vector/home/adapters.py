"""Adapter port: how the home service talks to a hub or to the simulator.

Adapters are synchronous (the service runs them in a worker thread). They never decide whether
a command may run: that is Guardian's job, before the adapter is called.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

from vector.home.model import Command, Device, DeviceState

AdapterKind = Literal["simulator", "home_assistant"]


@dataclass(frozen=True)
class Discovered:
    """A device an adapter reports, with its current state."""

    device: Device
    state: DeviceState


class HomeAdapter(Protocol):
    name: str  # registry key, also the ``adapter`` field of its devices
    kind: AdapterKind
    simulated: bool  # True only for the virtual home simulator
    real: bool  # True when commands reach physical devices

    def describe(self) -> dict[str, object]: ...

    def health(self) -> tuple[str, list[str]]: ...

    def network_host(self) -> str | None:
        """The host contacted by reads and commands (None for local adapters)."""
        ...

    def discover(self) -> list[Discovered]: ...

    def read(self, device: Device) -> DeviceState: ...

    def apply(self, device: Device, command: Command) -> None: ...
