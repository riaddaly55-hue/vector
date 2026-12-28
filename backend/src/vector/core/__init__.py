"""Core Intelligence Engine v0: understanding, context, orchestration and verification.

The Core coordinates; it does not contain provider code. Model calls go Core -> Model Router
-> ModelClient (Guardian authorization) -> provider adapter.
"""

from vector.core.context import ContextBundle, ContextManager, ContextOverflow
from vector.core.lifecycle import TERMINAL, InvalidTransition, TaskState
from vector.core.orchestrator import (
    ChatCommand,
    CoreConfig,
    CoreEngine,
    Emit,
    StudioModel,
    TaskOutcome,
)
from vector.core.understanding import Understanding, understand
from vector.core.verification import Check, Verification

__all__ = [
    "TERMINAL",
    "ChatCommand",
    "Check",
    "ContextBundle",
    "ContextManager",
    "ContextOverflow",
    "CoreConfig",
    "CoreEngine",
    "Emit",
    "InvalidTransition",
    "StudioModel",
    "TaskOutcome",
    "TaskState",
    "Understanding",
    "Verification",
    "understand",
]
