"""Routing and spending policy, derived from settings and detected hardware."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from decimal import ROUND_CEILING, Decimal
from typing import Any, Literal

from vector.kernel.config import Settings
from vector.kernel.hardware import HardwareProfile

MICROS = Decimal(1_000_000)


def usd_to_micros(value: float | Decimal | str) -> int:
    return int((Decimal(str(value)) * MICROS).to_integral_value(rounding=ROUND_CEILING))


def micros_to_usd(value: int) -> str:
    return str((Decimal(value) / MICROS).quantize(Decimal("0.000001")))


@dataclass(frozen=True)
class RoutingPolicy:
    paid_spending_enabled: bool = False
    per_request_micros: int = 250_000
    daily_micros: int = 2_000_000
    monthly_micros: int = 30_000_000
    max_output_tokens_cap: int = 8192
    unknown_pricing: Literal["block", "allow"] = "block"
    unknown_pricing_daily_requests: int = 0
    preferred_providers: tuple[str, ...] = ()
    personal_providers: tuple[str, ...] = ()
    excluded_models: tuple[str, ...] = ()
    # Largest local model in billions of parameters; 0 means "no local inference".
    local_max_params_b: float = 0.0
    local_limit_basis: str = "default"
    failure_ttl_s: int = 120
    # Remote providers whose free tier the owner authorized (zero cost, quota-limited).
    free_tier_providers: tuple[str, ...] = ()
    # ... and the exact "provider/model" keys that free tier covers (both must be listed)
    free_tier_models: tuple[str, ...] = ()

    @classmethod
    def from_settings(cls, settings: Settings, hardware: HardwareProfile) -> RoutingPolicy:
        limit, basis = local_limit(settings.local_model_max_params_b, hardware)
        return cls(
            paid_spending_enabled=settings.paid_spending_enabled,
            per_request_micros=usd_to_micros(settings.budget_per_request_usd),
            daily_micros=usd_to_micros(settings.budget_daily_usd),
            monthly_micros=usd_to_micros(settings.budget_monthly_usd),
            max_output_tokens_cap=settings.max_output_tokens_cap,
            unknown_pricing=settings.unknown_pricing_policy,
            unknown_pricing_daily_requests=settings.unknown_pricing_daily_requests,
            preferred_providers=tuple(settings.router_preferred_providers),
            personal_providers=tuple(settings.router_personal_providers),
            excluded_models=tuple(settings.router_excluded_models),
            local_max_params_b=limit,
            local_limit_basis=basis,
            failure_ttl_s=settings.router_failure_ttl_s,
            free_tier_providers=tuple(settings.router_free_tier_providers),
            free_tier_models=tuple(settings.router_free_tier_models),
        )

    def public_view(self) -> dict[str, Any]:
        view = asdict(self)
        for key in ("per_request_micros", "daily_micros", "monthly_micros"):
            view[key.replace("_micros", "_usd")] = micros_to_usd(view.pop(key))
        return view


def local_limit(configured: float | None, hw: HardwareProfile) -> tuple[float, str]:
    """How large a local model may be. Explicit configuration always wins.

    Without it, the limit follows detected memory: a 4-bit 1.5B model needs about 1.2 GB on
    top of V.E.C.T.O.R. itself (see ``kernel.hardware``). This only decides which *already
    installed* models may be selected; nothing is downloaded or started.
    """
    if configured is not None:
        return configured, "configured (local_model_max_params_b)"
    avail = hw.mem_available_mb
    if not hw.local_llm_feasible or avail is None:
        return 0.0, "hardware: local inference not feasible with detected memory"
    if avail < 3000:
        return 1.5, f"hardware: {avail} MB available"
    if avail < 6000:
        return 3.0, f"hardware: {avail} MB available"
    return 8.0, f"hardware: {avail} MB available"
