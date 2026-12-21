"""The routing rules. ``evaluate`` is a pure function: same inputs, same decision.

Every candidate is checked against every rule and all failed rules are reported, so a
decision always explains why each model was or was not eligible. Eligible candidates are
then ranked by a fixed, documented key.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from decimal import ROUND_CEILING, Decimal

from vector.providers.capabilities import Role
from vector.router.candidates import Candidate
from vector.router.policy import RoutingPolicy, micros_to_usd
from vector.router.types import (
    BudgetView,
    CandidateView,
    CostEligibility,
    Evaluation,
    Rejection,
    RejectReason,
    RouteRequest,
)

RANKING = (
    "preferred provider order (request, then policy)",
    "local first when prefer_local",
    "higher declared 'fast' level when latency=prefer_fast",
    "smallest capability level above the requirement (no over-provisioning)",
    "lowest worst-case cost (unknown price last)",
    "provider id, then model id (stable tie-break)",
)


def worst_case_micros(c: Candidate, request: RouteRequest) -> int | None:
    """Upper bound on cost: all input tokens plus the full output allowance."""
    pricing = c.model.pricing
    if c.local:
        return 0
    if pricing is None:
        return None
    micros = (
        Decimal(request.input_tokens) * pricing.input_per_mtok
        + Decimal(request.max_output_tokens) * pricing.output_per_mtok
    )
    return int(micros.to_integral_value(rounding=ROUND_CEILING))


def _eligibility(c: Candidate, policy: RoutingPolicy) -> CostEligibility:
    if c.local:
        return "free_local"
    if c.model.pricing is not None:
        return "priced"
    # A free tier the owner explicitly authorized: no price is invented; the call is
    # treated as zero-cost and labelled so in every decision and report.
    if (
        c.model.provider in policy.free_tier_providers
        and f"{c.model.provider}/{c.model.id}" in policy.free_tier_models
    ):
        return "owner_free_tier"
    return "unknown_price"


def _check(
    c: Candidate,
    request: RouteRequest,
    policy: RoutingPolicy,
    budget: BudgetView | None,
    origin_provider: str | None,
    exclude: frozenset[str],
) -> list[RejectReason]:
    m = c.model
    out: list[RejectReason] = []

    def no(code: str, detail: str) -> None:
        out.append(RejectReason(code=code, detail=detail))

    # 1. availability
    if not c.configured:
        no("not_configured", f"provider {m.provider!r} is not configured")
    if c.failing:
        # a used-up daily quota is its own code: waiting a minute will not help, so callers
        # must not retry it as "busy" (Gemini's free tier, quota per model)
        no("daily_quota_used" if "quota_daily" in c.failing else "provider_unavailable", c.failing)
    if c.key in exclude:
        no("failed_this_request", "already attempted for this request and failed")
    if (
        m.provider in request.excluded_providers
        or c.key in request.excluded_models
        or c.key in policy.excluded_models
    ):
        no("excluded", "excluded by request or policy")

    # 2. capability (declared, evidenced claims only)
    claim = m.claim(request.role)
    if claim is None:
        no("missing_capability", f"no declared {request.role.value!r} capability")
    elif claim.level < request.min_level:
        no(
            "capability_level",
            f"{request.role.value} level {int(claim.level)} < required {int(request.min_level)}",
        )
    for role in request.extra_roles:
        if m.claim(role) is None:
            no("missing_capability", f"no declared {role.value!r} capability")

    # 3. context window and output size (unknown limits are never assumed to fit)
    need = request.input_tokens + request.max_output_tokens
    if m.context_window is None:
        no("context_unknown", "context window not documented")
    elif need > m.context_window:
        no("context_exceeded", f"needs {need} tokens > context window {m.context_window}")
    if m.max_output_tokens is None:
        no("output_unknown", "maximum output not documented")
    elif request.max_output_tokens > m.max_output_tokens:
        no(
            "output_exceeded",
            f"max_output_tokens {request.max_output_tokens} > model limit {m.max_output_tokens}",
        )
    if request.max_output_tokens > policy.max_output_tokens_cap:
        no(
            "output_cap",
            f"max_output_tokens {request.max_output_tokens} > policy cap "
            f"{policy.max_output_tokens_cap}",
        )

    # 4. privacy
    if not c.local:
        if request.privacy == "confidential":
            no("privacy", "confidential data may only be processed locally")
        elif request.privacy == "personal" and m.provider not in policy.personal_providers:
            no(
                "privacy",
                f"personal data may not leave this machine for {m.provider!r} "
                "(not in router_personal_providers)",
            )
        if (
            origin_provider is not None
            and m.provider != origin_provider
            and request.privacy != "public"
            and not request.allow_cross_provider_fallback
        ):
            no(
                "cross_provider_fallback",
                f"{request.privacy} data was routed to {origin_provider!r}; moving it to "
                f"{m.provider!r} needs allow_cross_provider_fallback",
            )

    # 5. local hardware
    if c.local:
        if c.params_b is None:
            no("local_size_unknown", "parameter size unknown; cannot verify it fits in memory")
        elif c.params_b > policy.local_max_params_b:
            no(
                "local_hardware",
                f"{c.params_b:g}B parameters > local limit {policy.local_max_params_b:g}B "
                f"({policy.local_limit_basis})",
            )

    # 6. latency
    if request.latency == "require_fast" and m.claim(Role.FAST) is None:
        no("latency", "no declared 'fast' capability")

    # 7. cost
    eligibility = _eligibility(c, policy)
    worst = worst_case_micros(c, request)
    if eligibility == "unknown_price":
        if not policy.paid_spending_enabled:
            no("paid_spending_disabled", "remote model without a sourced price; paid spending off")
        elif policy.unknown_pricing == "block":
            no("unknown_price_blocked", "no sourced price; unknown prices are blocked by policy")
        elif budget is not None and budget.unknown_price_requests_left_today <= 0:
            no("unknown_price_quota", "daily quota for unknown-price requests is used up")
        if request.max_cost_usd is not None:
            no("max_cost", "price unknown, so the request's cost cap cannot be guaranteed")
    elif eligibility == "priced" and worst is not None:
        if worst > 0 and not policy.paid_spending_enabled:
            no("paid_spending_disabled", "paid spending is disabled")
        if worst > policy.per_request_micros:
            no(
                "per_request_limit",
                f"worst case {micros_to_usd(worst)} USD > per-request limit "
                f"{micros_to_usd(policy.per_request_micros)} USD",
            )
        if request.max_cost_usd is not None and Decimal(worst) > request.max_cost_usd * 1_000_000:
            no("max_cost", f"worst case {micros_to_usd(worst)} USD > request cap")
        if budget is not None and worst > budget.remaining_day_micros:
            no("daily_budget", f"worst case {micros_to_usd(worst)} USD > daily budget left")
        if budget is not None and worst > budget.remaining_month_micros:
            no("monthly_budget", f"worst case {micros_to_usd(worst)} USD > monthly budget left")
    return out


def _view(c: Candidate, request: RouteRequest, policy: RoutingPolicy) -> CandidateView:
    claim = c.model.claim(request.role)
    assert claim is not None
    worst = worst_case_micros(c, request)
    pricing = c.model.pricing
    return CandidateView(
        provider=c.model.provider,
        model=c.model.id,
        local=c.local,
        locality_basis=c.locality_basis,
        role=claim.role,
        level=claim.level,
        evidence_kind=claim.evidence.kind.value,
        evidence_source=claim.evidence.source,
        cost_eligibility=_eligibility(c, policy),
        worst_case_usd=micros_to_usd(worst) if worst else None,
        pricing_source=pricing.source if pricing and not c.local else None,
        pricing_as_of=pricing.as_of.isoformat() if pricing and not c.local else None,
    )


def _rank(c: Candidate, request: RouteRequest, policy: RoutingPolicy) -> tuple[object, ...]:
    order = list(dict.fromkeys((*request.preferred_providers, *policy.preferred_providers)))
    pref = order.index(c.model.provider) if c.model.provider in order else len(order)
    fast = c.model.claim(Role.FAST)
    claim = c.model.claim(request.role)
    over = int(claim.level) - int(request.min_level) if claim else 99
    worst = worst_case_micros(c, request)
    return (
        pref,
        0 if (request.prefer_local and c.local) else 1,
        -int(fast.level) if (request.latency == "prefer_fast" and fast) else 0,
        over,
        worst if worst is not None else 10**18,
        c.model.provider,
        c.model.id,
    )


def evaluate(
    request: RouteRequest,
    candidates: Iterable[Candidate],
    policy: RoutingPolicy,
    budget: BudgetView | None = None,
    *,
    origin_provider: str | None = None,
    exclude: frozenset[str] = frozenset(),
) -> Evaluation:
    eligible: list[Candidate] = []
    rejected: list[Rejection] = []
    for c in sorted(candidates, key=lambda x: (x.model.provider, x.model.id)):
        reasons = _check(c, request, policy, budget, origin_provider, exclude)
        if reasons:
            rejected.append(
                Rejection(provider=c.model.provider, model=c.model.id, reasons=tuple(reasons))
            )
        else:
            eligible.append(c)
    eligible.sort(key=lambda c: _rank(c, request, policy))
    views = [_view(c, request, policy) for c in eligible]
    constraints: dict[str, int | str | bool | None] = {
        "input_tokens": request.input_tokens,
        "max_output_tokens": request.max_output_tokens,
        "context_needed": request.input_tokens + request.max_output_tokens,
        "privacy": request.privacy,
        "latency": request.latency,
        "max_cost_usd": None if request.max_cost_usd is None else str(request.max_cost_usd),
        "origin_provider": origin_provider,
    }
    if not views:
        return Evaluation(
            status="no_eligible_model",
            task=request.task,
            required_role=request.role,
            required_level=request.min_level,
            extra_roles=request.extra_roles,
            selected=None,
            fallbacks=(),
            rejected=tuple(rejected),
            reason=_no_model_reason(request, rejected),
            constraints=constraints,
            ranking=RANKING,
        )
    top = views[0]
    return Evaluation(
        status="selected",
        task=request.task,
        required_role=request.role,
        required_level=request.min_level,
        extra_roles=request.extra_roles,
        selected=top,
        fallbacks=tuple(views[1:]),
        rejected=tuple(rejected),
        reason=_selected_reason(request, top, len(views)),
        constraints=constraints,
        ranking=RANKING,
    )


def _selected_reason(request: RouteRequest, top: CandidateView, eligible: int) -> str:
    cost = {
        "free_local": "local inference (no API cost)",
        "priced": f"worst case {top.worst_case_usd or '0'} USD from sourced price",
        "unknown_price": "price unknown; allowed only by explicit spending policy",
        "owner_free_tier": "owner-authorized free tier (no API cost; provider quota applies)",
    }[top.cost_eligibility]
    return (
        f"{top.provider}/{top.model} declares {top.role.value} level {int(top.level)} "
        f"({top.evidence_kind}) >= required {int(request.min_level)}; fits "
        f"{request.input_tokens + request.max_output_tokens} tokens; {request.privacy} data "
        f"allowed ({top.locality_basis}); {cost}; ranked first of {eligible} eligible"
    )


def _no_model_reason(request: RouteRequest, rejected: Sequence[Rejection]) -> str:
    if not rejected:
        return "no models are known: configure a provider or declare a local model"
    counts: dict[str, int] = {}
    for r in rejected:
        for code in dict.fromkeys(x.code for x in r.reasons):
            counts[code] = counts.get(code, 0) + 1
    top = ", ".join(f"{k} ({v})" for k, v in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))
    return (
        f"no eligible model for {request.task.value} (needs {request.role.value} >= "
        f"{int(request.min_level)}); {len(rejected)} rejected: {top}"
    )
