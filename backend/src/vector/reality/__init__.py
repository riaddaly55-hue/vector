"""Reality Engine V0: scene documents, parametric geometry, materials, kinematics and solvers.

Pure Python, no numpy, no network, no model calls. See ``docs/adr/0025-reality-engine-v0.md``
and ``docs/reality-engine.md``.
"""

from vector.reality.scene import SCHEMA

TOOL_IDS = (
    "reality.create",
    "reality.get",
    "reality.update",
    "reality.state",
    "reality.simulate",
    "reality.inspect",
)

__all__ = ["SCHEMA", "TOOL_IDS"]
