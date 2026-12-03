"""Interfaces for the next milestones. Declared only: nothing here is implemented or wired.

A Planner will turn a completed ``ReasoningResult`` into a plan; an Executor will carry out
authorised steps. Neither exists yet. The Reasoning Engine itself only recommends
(``RecommendedAction.executed`` is always ``False`` and ``requires_authorization`` always
``True``), and any future executor must pass every step through Guardian.
"""

from __future__ import annotations

from typing import Any, Protocol

from vector.reasoning.schemas import ReasoningResult


class Planner(Protocol):
    """Planned (not in this milestone)."""

    def plan(self, analysis: ReasoningResult) -> dict[str, Any]: ...


class Executor(Protocol):
    """Planned (not in this milestone). Every step must be authorised by Guardian first."""

    async def execute(self, step: dict[str, Any], *, authorization_id: str) -> dict[str, Any]: ...
