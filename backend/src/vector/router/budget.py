"""Budget enforcement: atomic reservations before a request, reconciliation after it.

Each reservation is checked and written inside one ``BEGIN IMMEDIATE`` transaction, so
concurrent requests are serialised by the database: together they can never reserve more
than the daily, monthly or per-request limit. Amounts are integer micro-USD.

Accounting rules:
* held reservations count at their full (worst-case) amount until settled;
* settled reservations count at the cost computed from provider-reported usage and the
  sourced price; if that is unknown the full hold is charged (never assumed free);
* a reservation is released (counts zero) only when the request provably did no billable
  work (refused before sending, rejected by the provider, rate limited...).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from vector.persistence.models import BudgetReservation
from vector.persistence.ports import Store
from vector.router.policy import RoutingPolicy, micros_to_usd
from vector.router.types import BudgetView, CostEligibility


class BudgetExceeded(Exception):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class Settlement:
    reservation: BudgetReservation
    overage_micros: int


class BudgetManager:
    def __init__(
        self,
        store: Store,
        policy: RoutingPolicy,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._store = store
        self.policy = policy
        self._clock = clock or (lambda: datetime.now(UTC))

    def _periods(self) -> tuple[datetime, str, str]:
        now = self._clock().astimezone(UTC)
        return now, now.strftime("%Y-%m-%d"), now.strftime("%Y-%m")

    def view(self) -> BudgetView:
        _, day, month = self._periods()
        with self._store.read() as uow:
            t = uow.budget.totals(day=day, month=month)
        return self._view(t)

    def _view(self, t: dict[str, int]) -> BudgetView:
        p = self.policy
        return BudgetView(
            remaining_day_micros=max(0, p.daily_micros - t["day_micros"]),
            remaining_month_micros=max(0, p.monthly_micros - t["month_micros"]),
            unknown_price_requests_left_today=max(
                0, p.unknown_pricing_daily_requests - t["day_unknown_price_requests"]
            ),
        )

    def reserve(
        self,
        *,
        decision_id: str,
        provider: str,
        model: str,
        eligibility: CostEligibility,
        amount_micros: int | None,
    ) -> BudgetReservation | None:
        """Atomically check limits and hold ``amount_micros``. Local models need no hold."""
        if eligibility in ("free_local", "owner_free_tier"):
            return None
        p = self.policy
        now, day, month = self._periods()
        with self._store.transaction() as uow:
            t = uow.budget.totals(day=day, month=month)
            if eligibility == "unknown_price":
                if not p.paid_spending_enabled:
                    raise BudgetExceeded("paid_spending_disabled", "paid spending is disabled")
                if p.unknown_pricing != "allow":
                    raise BudgetExceeded("unknown_price_blocked", "unknown prices are blocked")
                if t["day_unknown_price_requests"] >= p.unknown_pricing_daily_requests:
                    raise BudgetExceeded(
                        "unknown_price_quota",
                        f"{p.unknown_pricing_daily_requests} unknown-price requests/day used",
                    )
                kind, amount = "unknown_price", None
            else:
                if amount_micros is None or amount_micros < 0:
                    raise BudgetExceeded("invalid_amount", "a priced request needs an amount")
                if amount_micros > 0 and not p.paid_spending_enabled:
                    raise BudgetExceeded("paid_spending_disabled", "paid spending is disabled")
                if amount_micros > p.per_request_micros:
                    raise BudgetExceeded(
                        "per_request_limit",
                        f"{micros_to_usd(amount_micros)} > {micros_to_usd(p.per_request_micros)}",
                    )
                if t["day_micros"] + amount_micros > p.daily_micros:
                    raise BudgetExceeded(
                        "daily_budget",
                        f"{micros_to_usd(t['day_micros'])} used + "
                        f"{micros_to_usd(amount_micros)} > {micros_to_usd(p.daily_micros)}",
                    )
                if t["month_micros"] + amount_micros > p.monthly_micros:
                    raise BudgetExceeded(
                        "monthly_budget",
                        f"{micros_to_usd(t['month_micros'])} used + "
                        f"{micros_to_usd(amount_micros)} > {micros_to_usd(p.monthly_micros)}",
                    )
                kind, amount = "priced", amount_micros
            reservation = BudgetReservation(
                id=str(uuid.uuid4()),
                decision_id=decision_id,
                provider=provider,
                model=model,
                kind=kind,
                amount_micros=amount,
                status="held",
                period_day=day,
                period_month=month,
                created_at=now,
                updated_at=now,
            )
            uow.budget.insert(reservation)
            uow.changes.append(
                entity="budget_reservation",
                entity_id=reservation.id,
                op="insert",
                payload=reservation.model_dump(mode="json"),
            )
        return reservation

    def settle(
        self, reservation: BudgetReservation, *, actual_micros: int | None, basis: str
    ) -> Settlement:
        """Reconcile with actual usage. Unknown actual cost charges the full hold."""
        if actual_micros is None:
            settled, why = reservation.amount_micros, f"charged full hold: {basis}"
        else:
            settled, why = actual_micros, f"actual usage: {basis}"
        overage = max(0, (settled or 0) - (reservation.amount_micros or 0))
        if reservation.kind == "unknown_price":
            overage = 0
        return self._finish(reservation, "settled", settled, overage, why)

    def release(self, reservation: BudgetReservation, *, basis: str) -> Settlement:
        """The request did no billable work: the hold no longer counts."""
        return self._finish(reservation, "released", 0, 0, f"released: {basis}")

    def _finish(
        self,
        reservation: BudgetReservation,
        status: str,
        settled: int | None,
        overage: int,
        basis: str,
    ) -> Settlement:
        now = self._clock().astimezone(UTC)
        with self._store.transaction() as uow:
            changed = uow.budget.settle(
                reservation.id,
                status=status,
                settled_micros=settled,
                overage_micros=overage,
                basis=basis[:300],
                updated_at=now.isoformat(),
            )
            final = uow.budget.get(reservation.id)
            assert final is not None
            if changed:
                uow.changes.append(
                    entity="budget_reservation",
                    entity_id=reservation.id,
                    op="update",
                    payload=final.model_dump(mode="json"),
                )
        return Settlement(final, overage if changed else 0)

    def status(self, *, recent: int = 20) -> dict[str, Any]:
        _, day, month = self._periods()
        with self._store.read() as uow:
            t = uow.budget.totals(day=day, month=month)
            items = uow.budget.list(limit=recent, offset=0)
        v = self._view(t)
        return {
            "period": {"day": day, "month": month, "timezone": "UTC"},
            "policy": self.policy.public_view(),
            "spent": {
                "day_usd": micros_to_usd(t["day_micros"]),
                "month_usd": micros_to_usd(t["month_micros"]),
                "held_reservations_today": t["day_held"],
                "unknown_price_requests_today": t["day_unknown_price_requests"],
            },
            "remaining": {
                "day_usd": micros_to_usd(v.remaining_day_micros),
                "month_usd": micros_to_usd(v.remaining_month_micros),
                "unknown_price_requests_today": v.unknown_price_requests_left_today,
            },
            "note": "spent = settled cost + amounts still held; costs are estimates from "
            "sourced prices and provider-reported tokens, not provider invoices",
            "recent": [r.model_dump(mode="json") for r in items],
        }
