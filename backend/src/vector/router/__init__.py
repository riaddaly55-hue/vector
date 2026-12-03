"""Model Router v0: rules-based, deterministic, explainable model selection (ADR-0017).

The router chooses a provider/model for a task and enforces the budget; it does not plan,
reason or run tools. Every call it makes goes through ``ModelClient``, so Guardian
authorizes each attempt and the router can never route around a refusal.
"""

from vector.router.budget import BudgetExceeded, BudgetManager
from vector.router.candidates import Candidate, LocalityConfig, build_candidates
from vector.router.engine import evaluate
from vector.router.policy import RoutingPolicy
from vector.router.service import (
    ModelRouter,
    RouteAttempt,
    RoutedResult,
    RoutedStreamEnd,
    RoutingError,
    StreamIncomplete,
    input_token_bound,
)
from vector.router.types import (
    TASK_ROLES,
    BudgetView,
    CandidateView,
    Complexity,
    Evaluation,
    Privacy,
    Rejection,
    RouteRequest,
    TaskCategory,
)

__all__ = [
    "TASK_ROLES",
    "BudgetExceeded",
    "BudgetManager",
    "BudgetView",
    "Candidate",
    "CandidateView",
    "Complexity",
    "Evaluation",
    "LocalityConfig",
    "ModelRouter",
    "Privacy",
    "Rejection",
    "RouteAttempt",
    "RouteRequest",
    "RoutedResult",
    "RoutedStreamEnd",
    "RoutingError",
    "RoutingPolicy",
    "StreamIncomplete",
    "TaskCategory",
    "build_candidates",
    "evaluate",
    "input_token_bound",
]
