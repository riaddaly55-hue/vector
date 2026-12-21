"""Classify why no answer was produced, from what the Router actually recorded.

The ``cause`` is derived only from recorded rejection codes and attempt outcomes; it lets a
client tell the user *why* (no model configured, budget exhausted, provider down, ...)
without parsing English text. When the evidence is mixed the generic cause is used.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any, Literal

Cause = Literal[
    "no_model_configured",
    "no_eligible_model",
    "local_only",
    "budget_exhausted",
    "provider_unavailable",
    "guardian_refused",
    "timeout",
    "stream_incomplete",
    "context_exceeded",
    "cancelled",
    "interrupted",
    "provider_error",
    "verification_failed",
    "invalid_model_output",
    "internal_error",
]

BUDGET_CODES = frozenset(
    {
        "daily_budget",
        "monthly_budget",
        "per_request_limit",
        "max_cost",
        "unknown_price_quota",
    }
)
PROVIDER_DOWN_KINDS = frozenset({"unavailable", "network", "timeout", "server", "overloaded"})


def _codes(rejection: Mapping[str, Any]) -> set[str]:
    return {str(r.get("code")) for r in rejection.get("reasons", []) if isinstance(r, Mapping)}


def no_model_cause(
    rejected: Iterable[Mapping[str, Any]], attempts: Iterable[Mapping[str, Any]] = ()
) -> Cause:
    """Why the Router selected nothing (or ran out of candidates)."""
    attempts = list(attempts)
    if any(a.get("status") == "budget_refused" for a in attempts):
        return "budget_exhausted"
    configured = [r for r in rejected if "not_configured" not in _codes(r)]
    if not configured:
        if attempts and all(
            str(a.get("error_kind", a.get("status"))) in PROVIDER_DOWN_KINDS for a in attempts
        ):
            return "provider_unavailable"
        return "no_model_configured"
    codes = [_codes(r) for r in configured]
    if all("privacy" in c for c in codes) and all(
        any(
            isinstance(x, Mapping)
            and x.get("code") == "privacy"
            and "confidential" in str(x.get("detail", ""))
            for x in r.get("reasons", [])
        )
        for r in configured
    ):
        # every configured model is hosted and the data is local-only (confidential)
        return "local_only"
    if any(c and c <= BUDGET_CODES for c in codes):
        return "budget_exhausted"
    if all(c & {"provider_unavailable", "daily_quota_used"} for c in codes):
        return "provider_unavailable"
    if all(c & {"context_exceeded"} for c in codes):
        return "context_exceeded"
    return "no_eligible_model"


def decision_cause(detail: Mapping[str, Any]) -> Cause:
    """Cause from a stored routing decision (``RoutingDecisionRecord.detail``)."""
    rejected: list[Mapping[str, Any]] = list(detail.get("evaluation", {}).get("rejected", []))
    fallbacks = detail.get("fallbacks") or []
    if fallbacks:
        rejected = list(fallbacks[-1].get("rejected", []))
    attempts = list(detail.get("attempts") or [])
    tried = [a for a in attempts if a.get("status") not in (None, "budget_refused")]
    if tried and all(str(a.get("error_kind", "")) in PROVIDER_DOWN_KINDS for a in tried):
        return "provider_unavailable"
    return no_model_cause(rejected, attempts)


def provider_cause(kind: str) -> Cause:
    if kind == "forbidden":
        return "guardian_refused"
    if kind in PROVIDER_DOWN_KINDS:
        return "provider_unavailable" if kind != "timeout" else "timeout"
    return "provider_error"
