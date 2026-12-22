"""Detailed parametric designs (Directive #5 item B): generic machines built from features and
library components. Each design module exposes ``PARAMS`` (name -> (default, min, max, unit,
label)) and ``build(params) -> Design``; builders run only inside the forge worker."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

PARAM = tuple[float, float, float, str, str]


@dataclass
class DesignPart:
    name: str
    link: str
    shape: Any
    material: str
    kind: str  # custom part name or library component id, used to group the BOM
    density: float | None = None  # g/cm3 for custom parts; None for library parts
    mass_g: float | None = None  # datasheet mass for library parts
    library: str | None = None
    # library instances: the shape before placement and the placement (row-major 3x4), so a
    # mesher can tessellate each distinct component once and transform the copies
    local: Any = None
    placement: tuple[float, ...] | None = None
    mesh_key: str | None = None


@dataclass
class Joint:
    name: str
    parent: str
    child: str
    origin: tuple[float, float, float]
    axis: tuple[float, float, float]
    lower: float
    upper: float
    kind: str = "revolute"
    driver: str | None = None  # library id of the actuator


@dataclass
class Design:
    name: str
    parts: list[DesignPart]
    joints: list[Joint]
    links: list[str]
    features: list[dict[str, Any]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    # (joint names, minimum of the sum of their angles in degrees, reason): limits that depend on
    # two joints together, e.g. a folded shoulder plus elbow that would hit the base
    coupled: list[tuple[tuple[str, str], float, str]] = field(default_factory=list)

    def allowed(self, angles: dict[str, float]) -> bool:
        for j in self.joints:
            a = angles.get(j.name, 0.0)
            if not j.lower <= a <= j.upper:
                return False
        return all(sum(angles.get(n, 0.0) for n in names) >= lo for names, lo, _ in self.coupled)


def bounded(params: dict[str, Any], spec: dict[str, PARAM]) -> dict[str, float]:
    """Defaults plus overrides, each checked against its range; unknown names are refused."""
    out = {k: v[0] for k, v in spec.items()}
    for k, v in (params or {}).items():
        if k not in spec:
            raise ValueError(f"unknown parameter {k[:40]!r}")
        lo, hi = spec[k][1], spec[k][2]
        x = float(v)
        if not lo <= x <= hi:
            raise ValueError(f"{k} must be within {lo:g}-{hi:g} {spec[k][3]}")
        out[k] = x
    return out
