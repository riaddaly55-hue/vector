"""Core task lifecycle. Every transition is validated and persisted (``core_task_event``)."""

from __future__ import annotations

from enum import StrEnum


class TaskState(StrEnum):
    RECEIVED = "received"
    UNDERSTANDING = "understanding"
    CONTEXT_LOADING = "context_loading"
    MODEL_SELECTION = "model_selection"
    EXECUTING = "executing"
    REASONING = "reasoning"  # the Reasoning Engine's model stages (instead of EXECUTING)
    PLANNING = "planning"  # the Planning Engine drafts / refines a plan (never executes it)
    VERIFYING = "verifying"
    COMPLETED = "completed"
    WAITING_FOR_CLARIFICATION = "waiting_for_clarification"
    BLOCKED = "blocked"
    FAILED = "failed"
    CANCELLED = "cancelled"


S = TaskState
TERMINAL = frozenset({S.COMPLETED, S.WAITING_FOR_CLARIFICATION, S.BLOCKED, S.FAILED, S.CANCELLED})
_ABORT = {S.FAILED, S.CANCELLED}

TRANSITIONS: dict[TaskState, frozenset[TaskState]] = {
    S.RECEIVED: frozenset({S.UNDERSTANDING, *_ABORT}),
    # EXECUTING straight from UNDERSTANDING: a deterministic modelling or perception request (no
    # model is selected; the Reality Engine runs through the tool service and Guardian, a camera
    # observation comes from the user's browser).
    S.UNDERSTANDING: frozenset(
        {S.CONTEXT_LOADING, S.EXECUTING, S.WAITING_FOR_CLARIFICATION, *_ABORT}
    ),
    S.CONTEXT_LOADING: frozenset({S.MODEL_SELECTION, S.BLOCKED, *_ABORT}),
    S.MODEL_SELECTION: frozenset({S.EXECUTING, S.REASONING, S.PLANNING, S.BLOCKED, *_ABORT}),
    S.EXECUTING: frozenset({S.VERIFYING, S.BLOCKED, *_ABORT}),
    S.REASONING: frozenset({S.VERIFYING, S.PLANNING, S.BLOCKED, *_ABORT}),
    S.PLANNING: frozenset({S.VERIFYING, S.BLOCKED, *_ABORT}),
    S.VERIFYING: frozenset({S.COMPLETED, *_ABORT}),
    **{t: frozenset() for t in TERMINAL},
}


class InvalidTransition(RuntimeError):
    pass


def check_transition(current: TaskState, target: TaskState) -> None:
    if target not in TRANSITIONS[current]:
        raise InvalidTransition(f"{current.value} -> {target.value} is not allowed")
