"""Parametric Engineering Design and Optimization V0: a pure library that turns a concept
architecture into a quantitative design model.

Modules: ``spec`` (``design.spec.v0``: subsystems, components, interfaces, parameters with
provenance and uncertainty, design variables, equations, dynamics, constraints, objectives),
``convert`` (draft from a concept architecture), ``model`` (dependencies and dimensional checks,
reusing the concept engine's unit table and tree-walking checker), ``configs`` (bounded
configuration generation), ``evaluate`` (requests for and interpretation of
``science.evaluate_model`` and ``science.simulate_ode``), ``sensitivity`` (local and
one-at-a-time interval analysis), ``optimize`` (Pareto comparison via the engineering engine
and bounded refinement), ``verify`` (separate verification levels), ``project`` (versions,
changes, lifecycle) and ``report``.

The library has no I/O and computes no values: every calculation and simulation is a
Guardian-checked tool call made by ``vector.tools.design``. Missing values stay unknown.
"""

from __future__ import annotations

from vector.design.spec import SCHEMA, DesignSpec

TOOL_IDS = (
    "design.create",
    "design.update",
    "design.generate",
    "design.evaluate",
    "design.sensitivity",
    "design.optimize",
    "design.verify",
    "design.inspect",
    "design.report",
)

__all__ = ["SCHEMA", "TOOL_IDS", "DesignSpec"]
