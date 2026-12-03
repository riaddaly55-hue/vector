"""Usage records and cost estimation. Reported usage and estimated cost are kept apart."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal

from vector.persistence.models import UsageRecord
from vector.persistence.ports import Store
from vector.providers.types import Pricing, TokenUsage

log = logging.getLogger(__name__)

UsageSink = Callable[[UsageRecord], None]
MTOK = Decimal(1_000_000)


def estimate_cost(usage: TokenUsage, pricing: Pricing | None) -> tuple[str, Decimal | None]:
    """Return ("estimated", amount) only with a sourced price AND both token counts."""
    if pricing is None or usage.input_tokens is None or usage.output_tokens is None:
        return "unknown", None
    amount = (
        Decimal(usage.input_tokens) * pricing.input_per_mtok
        + Decimal(usage.output_tokens) * pricing.output_per_mtok
    ) / MTOK
    return "estimated", amount.quantize(Decimal("0.000001"))


def build_record(
    *,
    provider: str,
    model: str,
    operation: str,
    status: str,
    usage: TokenUsage,
    duration_ms: int,
    pricing: Pricing | None,
    error_kind: str | None = None,
    request_id: str | None = None,
    conversation_id: str | None = None,
    routing_decision_id: str | None = None,
) -> UsageRecord:
    cost_status, amount = estimate_cost(usage, pricing)
    return UsageRecord(
        id=str(uuid.uuid4()),
        provider=provider,
        model=model,
        operation=operation,
        status=status,
        error_kind=error_kind,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        usage_source="provider" if usage.reported else "none",
        duration_ms=max(0, duration_ms),
        cost_status=cost_status,
        cost_estimate_usd=None if amount is None else str(amount),
        pricing_source=pricing.source if (pricing and amount is not None) else None,
        provider_request_id=request_id,
        conversation_id=conversation_id,
        routing_decision_id=routing_decision_id,
        created_at=datetime.now(UTC),
    )


class PersistentUsageSink:
    """Writes usage records (and their op-log entry) to the relational store."""

    def __init__(self, store: Store) -> None:
        self._store = store

    def __call__(self, record: UsageRecord) -> None:
        try:
            with self._store.transaction() as uow:
                uow.usage.insert(record)
                uow.changes.append(
                    entity="usage_record",
                    entity_id=record.id,
                    op="insert",
                    payload=record.model_dump(mode="json"),
                )
        except Exception:  # accounting must never break the response the user is waiting for
            log.exception("failed to record usage for %s/%s", record.provider, record.model)
