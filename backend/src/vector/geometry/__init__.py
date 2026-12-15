"""Geometry and CAD intelligence V0 (Day 21): a pure library that turns parametric designs
(``vector.design``) into structured geometric models and assemblies.

Bounded primitives (box, hollow box, cylinder, sphere, cone/frustum, extrusion of a circle,
rectangle or simple polygon) in a hierarchy of coordinate frames; mates for relative
placement; validation, interference (with certified distance bounds and the method that
decided each result), clearance and containment rules; a glTF 2.0 visualisation export; version
history and staleness against the source design. It imports no CAD kernel, runs no code and
touches no file, network, storage or Guardian: the tool service does that.

Mesh CAD (``solid``, ``csg``, ``sketch``, ``meshio``, ``cad``; docs/cad-csg.md): closed triangle
solids with mass properties and validation, BSP booleans (union, difference, intersection),
sketch profiles (lines, arcs, filleted rectangles, circles, slots) extruded with holes or
revolved, STL/OBJ/glTF export and STL import, and a parametric plate workflow. Their tools are
``CAD_TOOL_IDS`` (``vector.tools.geometry_cad``).
"""

from vector.geometry.cad import CAD_TOOL_IDS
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

__all__ = ["CAD_TOOL_IDS", "SCHEMA", "TOOL_IDS", "GeometrySpec"]
