"""The scene document (``reality.scene.v1``): a renderer-independent description of a 3D model.

Conventions: SI units throughout (metre, radian, second, kilogram), right-handed axes, **Z up**.
A component's ``transform`` places it in its parent's frame (``p_parent = R·p + t``), the
rotation given as a unit quaternion in glTF order ``(x, y, z, w)``. A joint moves its child
component about
or along an axis through ``origin``, both expressed in the parent's frame, by the joint
coordinate ``q``: the child's frame becomes ``T(origin) · Motion(axis, q) · T(−origin) ·
transform``. A component without a joint is rigidly attached to its parent.

Geometry is never stored: each component names a **generator** and its parameters, and the
engine regenerates the mesh. ``depends_on`` lists the scene parameters that shape or place a
component, so a parameter change can be traced to the geometry it changes. The document holds
no code and no expression language: values are numbers, and derived values are computed by the
template that built the scene and recorded with the formula that produced them.

Serialisation is canonical (sorted keys, no whitespace, floats as ``repr``), so the same scene
always has the same SHA-256 digest.
"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from vector.reality.materials import Material

SCHEMA = "reality.scene.v1"
ID = r"^[a-z][a-z0-9_]{0,47}$"
MAX_COMPONENTS = 400
MAX_JOINTS = 400
MAX_PARAMETERS = 200

Scalar = float | int | bool | str
GeneratorValue = Scalar | list[dict[str, float]]


class Parameter(BaseModel):
    """A named, editable or derived quantity of the scene."""

    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=ID)
    label: str = Field(min_length=1, max_length=80)
    kind: Literal["count", "length", "angle", "speed", "ratio", "choice"]
    value: float | int | str
    unit: str = ""  # display unit: mm, deg, rpm, ... ; ``si`` holds the converted value
    si: float | None = None
    source: Literal["user", "default", "assumed_by_request", "derived"]
    editable: bool = True
    minimum: float | None = None
    maximum: float | None = None
    choices: list[str] = Field(default_factory=list)
    formula: str = ""  # for derived values: how it was computed
    note: str = ""


class Transform(BaseModel):
    model_config = ConfigDict(extra="forbid")
    translation: tuple[float, float, float] = (0.0, 0.0, 0.0)
    rotation: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 1.0)  # (x, y, z, w), glTF order

    @field_validator("rotation")
    @classmethod
    def _unit(cls, q: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
        n = math.sqrt(sum(c * c for c in q))
        if not math.isfinite(n) or abs(n - 1.0) > 1e-6:
            raise ValueError("rotation must be a unit quaternion (x, y, z, w)")
        return q

    @field_validator("translation")
    @classmethod
    def _finite(cls, t: tuple[float, float, float]) -> tuple[float, float, float]:
        if not all(math.isfinite(c) and abs(c) < 1e4 for c in t):
            raise ValueError("translation must be finite and within 10 km")
        return t


class Generator(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["spur_gear", "shaft", "box", "plate"]
    params: dict[str, GeneratorValue]


class Explode(BaseModel):
    """Where the component moves in an exploded view (direction in world axes, distance in m)."""

    model_config = ConfigDict(extra="forbid")
    direction: tuple[float, float, float] = (0.0, 0.0, 1.0)
    distance: float = Field(0.0, ge=0.0, le=10.0)


class Component(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=ID)
    name: str = Field(min_length=1, max_length=80)
    role: Literal["gear", "shaft", "frame", "base", "part"] = "part"
    parent: str | None = None
    generator: Generator
    transform: Transform = Transform()
    material: str
    visible: bool = True
    explode: Explode = Explode()
    depends_on: list[str] = Field(default_factory=list)  # scene parameters that shape or place it
    metadata: dict[str, Scalar] = Field(default_factory=dict)


class Joint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=ID)
    type: Literal["fixed", "revolute", "prismatic"]
    parent: str | None  # None = the world (ground)
    child: str
    origin: tuple[float, float, float] = (0.0, 0.0, 0.0)  # in the parent's frame
    axis: tuple[float, float, float] = (0.0, 0.0, 1.0)  # unit vector in the parent's frame
    initial: float = 0.0  # rad or m: the coordinate at t = 0
    lower: float | None = None
    upper: float | None = None

    @field_validator("axis")
    @classmethod
    def _axis(cls, a: tuple[float, float, float]) -> tuple[float, float, float]:
        n = math.sqrt(sum(c * c for c in a))
        if not math.isfinite(n) or abs(n - 1.0) > 1e-6:
            raise ValueError("joint axis must be a unit vector")
        return a


class GearCoupling(BaseModel):
    """q_driven = q_driven⁰ + ratio · (q_driver − q_driver⁰); external pair: ratio = −z₁/z₂."""

    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=ID)
    kind: Literal["external_spur"] = "external_spur"
    driver_joint: str
    driven_joint: str
    driver_gear: str
    driven_gear: str
    teeth_driver: int = Field(ge=1)
    teeth_driven: int = Field(ge=1)
    centre_distance_m: float = Field(gt=0)

    @property
    def ratio(self) -> float:
        return -self.teeth_driver / self.teeth_driven


class Driver(BaseModel):
    model_config = ConfigDict(extra="forbid")
    joint: str
    kind: Literal["constant_rate"] = "constant_rate"
    rate: float  # rad/s (revolute) or m/s (prismatic)

    @field_validator("rate")
    @classmethod
    def _rate(cls, r: float) -> float:
        if not math.isfinite(r) or abs(r) > 1e4:
            raise ValueError("driver rate must be finite and at most 10⁴ per second")
        return r


class Template(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: Literal["gear_train"]
    version: int = 1


class SceneDocument(BaseModel):
    schema_: Literal["reality.scene.v1"] = Field("reality.scene.v1", alias="schema")
    name: str = Field(min_length=1, max_length=120)
    description: str = Field("", max_length=2000)
    units: dict[str, str] = Field(
        default_factory=lambda: {"length": "m", "angle": "rad", "time": "s", "mass": "kg"}
    )
    axes: dict[str, str] = Field(default_factory=lambda: {"up": "+Z", "handedness": "right"})
    template: Template | None = None
    parameters: list[Parameter] = Field(default_factory=list, max_length=MAX_PARAMETERS)
    materials: dict[str, Material] = Field(default_factory=dict)
    components: list[Component] = Field(default_factory=list, max_length=MAX_COMPONENTS)
    joints: list[Joint] = Field(default_factory=list, max_length=MAX_JOINTS)
    couplings: list[GearCoupling] = Field(default_factory=list, max_length=MAX_JOINTS)
    drivers: list[Driver] = Field(default_factory=list, max_length=MAX_JOINTS)
    animation: Literal["kinematic", "visual", "none"] = "kinematic"
    version: int = Field(1, ge=1)

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    @model_validator(mode="after")
    def _references(self) -> SceneDocument:
        if self.units != {"length": "m", "angle": "rad", "time": "s", "mass": "kg"}:
            raise ValueError("scene units are fixed to SI (m, rad, s, kg)")
        ids = [c.id for c in self.components]
        if len(ids) != len(set(ids)):
            raise ValueError("component ids must be unique")
        known = set(ids)
        params = {p.id for p in self.parameters}
        if len(params) != len(self.parameters):
            raise ValueError("parameter ids must be unique")
        for c in self.components:
            if c.parent is not None and c.parent not in known:
                raise ValueError(f"component {c.id}: unknown parent {c.parent}")
            if c.material not in self.materials:
                raise ValueError(f"component {c.id}: unknown material {c.material}")
            for sp in c.depends_on:
                if sp not in params:
                    raise ValueError(f"component {c.id}: depends on unknown parameter {sp}")
        # the parent chain must be a forest (no cycles)
        parent = {c.id: c.parent for c in self.components}
        for c in self.components:
            seen = {c.id}
            p = c.parent
            while p is not None:
                if p in seen:
                    raise ValueError(f"component {c.id}: parent cycle")
                seen.add(p)
                p = parent[p]
        jids = [j.id for j in self.joints]
        if len(jids) != len(set(jids)):
            raise ValueError("joint ids must be unique")
        children = [j.child for j in self.joints]
        if len(children) != len(set(children)):
            raise ValueError("a component can be the child of at most one joint")
        for j in self.joints:
            if j.child not in known:
                raise ValueError(f"joint {j.id}: unknown child {j.child}")
            if j.parent is not None and j.parent not in known:
                raise ValueError(f"joint {j.id}: unknown parent {j.parent}")
            if parent[j.child] != j.parent:
                raise ValueError(f"joint {j.id}: its parent must be the child's parent component")
            if j.lower is not None and j.upper is not None and j.lower > j.upper:
                raise ValueError(f"joint {j.id}: lower limit above upper limit")
        jset = set(jids)
        for cp in self.couplings:
            for ref in (cp.driver_joint, cp.driven_joint):
                if ref not in jset:
                    raise ValueError(f"coupling {cp.id}: unknown joint {ref}")
            for ref in (cp.driver_gear, cp.driven_gear):
                if ref not in known:
                    raise ValueError(f"coupling {cp.id}: unknown gear {ref}")
        for d in self.drivers:
            if d.joint not in jset:
                raise ValueError(f"driver: unknown joint {d.joint}")
        return self

    def component(self, cid: str) -> Component:
        for c in self.components:
            if c.id == cid:
                return c
        raise KeyError(cid)

    def parameter(self, pid: str) -> Parameter:
        for p in self.parameters:
            if p.id == pid:
                return p
        raise KeyError(pid)

    def canonical(self) -> str:
        return canonical_json(self.model_dump(mode="json", by_alias=True))

    def digest(self) -> str:
        return hashlib.sha256(self.canonical().encode("utf-8")).hexdigest()


def canonical_json(value: Any) -> str:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def generator_key(g: Generator) -> str:
    """Identity of a component's geometry: same generator and parameters, same mesh."""
    return hashlib.sha256(
        canonical_json({"type": g.type, "params": g.params}).encode("utf-8")
    ).hexdigest()[:24]
