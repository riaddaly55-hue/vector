"""Capability maturity registry (M0–M5).

The registry is the single source of truth for what is actually built. The HUD and
docs must never present a capability above its recorded maturity.
"""

from __future__ import annotations

from enum import StrEnum
from importlib import resources
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, ValidationError, field_validator

from vector.kernel.errors import RegistryError


class Maturity(StrEnum):
    M0 = "M0"  # Proposed capability
    M1 = "M1"  # Approved design
    M2 = "M2"  # Implementation started
    M3 = "M3"  # Implementation completed
    M4 = "M4"  # Tested and verified
    M5 = "M5"  # Production-ready


MATURITY_LABELS: dict[Maturity, str] = {
    Maturity.M0: "Proposed",
    Maturity.M1: "Approved design",
    Maturity.M2: "Implementation started",
    Maturity.M3: "Implementation completed",
    Maturity.M4: "Tested and verified",
    Maturity.M5: "Production-ready",
}


class Capability(BaseModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*$")
    name: str
    phase: int = Field(ge=1, le=20)
    maturity: Maturity
    notes: str = ""

    @field_validator("name")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("name must not be empty")
        return value


class CapabilityRegistry:
    def __init__(self, capabilities: list[Capability]) -> None:
        ids = [c.id for c in capabilities]
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        if dupes:
            raise RegistryError(f"duplicate capability ids: {dupes}")
        self._items = {c.id: c for c in capabilities}

    @classmethod
    def from_yaml_text(cls, text: str) -> CapabilityRegistry:
        data: Any = yaml.safe_load(text) or {}
        raw = data.get("capabilities") if isinstance(data, dict) else None
        if not isinstance(raw, list):
            raise RegistryError("registry must contain a 'capabilities' list")
        try:
            return cls([Capability.model_validate(item) for item in raw])
        except ValidationError as exc:
            raise RegistryError(str(exc)) from exc

    @classmethod
    def load(cls, path: Path | None = None) -> CapabilityRegistry:
        if path is not None:
            return cls.from_yaml_text(path.read_text(encoding="utf-8"))
        ref = resources.files("vector.config").joinpath("capabilities.yaml")
        return cls.from_yaml_text(ref.read_text(encoding="utf-8"))

    def get(self, cap_id: str) -> Capability | None:
        return self._items.get(cap_id)

    def all(self) -> list[Capability]:
        return sorted(self._items.values(), key=lambda c: (c.phase, c.id))

    def at_least(self, cap_id: str, level: Maturity) -> bool:
        cap = self._items.get(cap_id)
        order = list(Maturity)
        return cap is not None and order.index(cap.maturity) >= order.index(level)

    def summary(self) -> dict[str, int]:
        counts = {m.value: 0 for m in Maturity}
        for cap in self._items.values():
            counts[cap.maturity.value] += 1
        return counts
