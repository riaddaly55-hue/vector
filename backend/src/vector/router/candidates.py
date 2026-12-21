"""Turn the catalog + registry into router candidates with verified locality and health.

Locality is never assumed: a provider is local only if its endpoint is a loopback address
(and, for a generic OpenAI-compatible endpoint, the owner explicitly said so), and a model is
local only if the provider did not report it as a hosted/remote model.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from vector.kernel.config import Settings, is_loopback_host
from vector.providers.catalog import ModelCatalog
from vector.providers.registry import ProviderRegistry
from vector.providers.types import ModelInfo

_SIZE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*([mMbB])\s*$")


@dataclass(frozen=True)
class LocalityConfig:
    """provider id -> (is local, why)."""

    providers: Mapping[str, tuple[bool, str]]

    @classmethod
    def from_settings(cls, settings: Settings) -> LocalityConfig:
        def host(url: str | None) -> str:
            return urlsplit(url or "").hostname or ""

        ollama = is_loopback_host(host(settings.ollama_base_url))
        compat = settings.openai_compat_is_local and is_loopback_host(
            host(settings.openai_compat_base_url)
        )
        return cls(
            {
                "ollama": (
                    ollama,
                    "loopback Ollama endpoint" if ollama else "Ollama endpoint is not loopback",
                ),
                "openai_compat": (
                    compat,
                    "owner-declared local loopback endpoint"
                    if compat
                    else "OpenAI-compatible endpoint not declared local",
                ),
            }
        )

    def classify(self, model: ModelInfo) -> tuple[bool, str]:
        local, why = self.providers.get(model.provider, (False, "remote provider"))
        if not local:
            return False, why
        if model.details.get("remote") or model.id.endswith((":cloud", "-cloud")):
            return False, "provider reports a hosted (remote) model"
        return True, why


@dataclass(frozen=True)
class Candidate:
    model: ModelInfo
    configured: bool
    local: bool
    locality_basis: str
    failing: str | None  # why the provider (or this model) is currently considered unavailable
    params_b: float | None

    @property
    def key(self) -> str:
        return f"{self.model.provider}/{self.model.id}"


def parse_params_b(value: str | None) -> float | None:
    """'3.2B' -> 3.2, '500M' -> 0.5. Anything else is unknown (None)."""
    if not value:
        return None
    m = _SIZE.match(value)
    if not m:
        return None
    number = float(m.group(1))
    return number / 1000 if m.group(2) in "mM" else number


RATE_LIMIT_TTL_S = 20
# Gemini's per-day request quotas reset at midnight Pacific time
QUOTA_RESET_TZ = ZoneInfo("America/Los_Angeles")


def seconds_to_quota_reset(when: datetime) -> float:
    """Seconds from ``when`` to the next midnight Pacific time (the daily quota reset)."""
    local = when.astimezone(QUOTA_RESET_TZ)
    reset = datetime.combine(local.date() + timedelta(days=1), time(0), QUOTA_RESET_TZ)
    return (reset - local).total_seconds()


def build_candidates(
    catalog: ModelCatalog,
    registry: ProviderRegistry,
    locality: LocalityConfig,
    *,
    failures: Mapping[str, tuple[datetime, str]] | None = None,
    failure_ttl_s: int = 120,
    now: datetime | None = None,
) -> list[Candidate]:
    now = now or datetime.now(UTC)
    configured = set(registry.ids())
    failing: dict[str, str] = {}
    for pid in configured:
        last = registry.last_health(pid)
        if (
            last is not None
            and last.state in {"unavailable", "error"}
            and last.checked_at is not None
            and (now - last.checked_at).total_seconds() < failure_ttl_s
        ):
            failing[pid] = f"last health check: {last.state}"
    for pid, (when, kind) in (failures or {}).items():
        # a rate limit on one model (provider/model key) is a per-minute window: a short
        # cool-down; a used-up daily quota keeps that model out until the quota resets, so the
        # router goes straight to the provider's next model (e.g. flash-lite -> flash)
        if kind == "quota_daily" and "/" in pid:
            ttl = seconds_to_quota_reset(when)
        elif kind == "rate_limited" and "/" in pid:
            ttl = min(failure_ttl_s, RATE_LIMIT_TTL_S)
        else:
            ttl = failure_ttl_s
        if (now - when).total_seconds() < ttl:
            failing[pid] = f"recent request failure: {kind}"
    out = []
    for model in catalog.list():
        local, basis = locality.classify(model)
        out.append(
            Candidate(
                model=model,
                configured=model.provider in configured,
                local=local,
                locality_basis=basis,
                failing=failing.get(model.provider) or failing.get(f"{model.provider}/{model.id}"),
                params_b=parse_params_b(model.details.get("parameter_size")),
            )
        )
    return out
