"""Spatial intelligence v0 (ADR-0026): the server side of camera perception.

The browser runs the detectors; frames never leave it. This package validates the structured
observations it sends, derives image-plane relations, keeps positions honest about their spatial
level, explains a scene in English and Arabic, and recognises perception requests. Pure Python:
no I/O, no Guardian, no web framework.
"""

from vector.perception.observation import SCHEMA, Observation

TOOL_IDS = (
    "perception.status",
    "perception.latest",
    "perception.describe",
    "perception.remember",
    "perception.forget",
)

__all__ = ["SCHEMA", "TOOL_IDS", "Observation"]
