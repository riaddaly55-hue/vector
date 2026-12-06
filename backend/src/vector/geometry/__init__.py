"""Geometry and CAD intelligence V0 (Day 21): a pure library that turns parametric designs
(``vector.design``) into structured geometric models and assemblies.

Bounded primitives (box, hollow box, cylinder, sphere, cone/frustum, extrusion of a circle,
rectangle or simple polygon) in a hierarchy of coordinate frames; mates for relative
placement; validation, interference (with certified distance bounds and the method that
decided each result), clearance and containment rules; a glTF 2.0 visualisation export; version
history and staleness against the source design. It imports no CAD kernel, runs no code and
touches no file, network, storage or Guardian: the tool service does that.
"""

from vector.geometry.spec import SCHEMA, GeometrySpec

TOOL_IDS = (
    "geometry.create",
    "geometry.update",
    "geometry.check",
    "geometry.export",
    "geometry.inspect",
    "geometry.status",
    "geometry.sync",
    "geometry.report",
)

__all__ = ["SCHEMA", "TOOL_IDS", "GeometrySpec"]
