"""Offline tests for the Model Router v0, the budget policy and the decision log.

No network, no API keys: providers are in-process fakes, prices are test fixtures with an
obviously fake source, and the clock is fixed so every decision is reproducible.
"""

from __future__ import annotations

import asyncio
import random
import threading
from collections.abc import Callable, Coroutine, Iterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from vector.api.app import API, AppContext, guardian_authorizer
from vector.guardian import Guardian
from vector.kernel.config import ConfigError, load_settings
from vector.kernel.hardware import detect
from vector.persistence import Database
from vector.providers import (
    ChatMessage,
    ErrorKind,
    GenerationRequest,
    GenerationResult,
    HealthStatus,
    ModelCatalog,
    ModelClient,
    ModelInfo,
    Pricing,
    ProviderError,
    ProviderRegistry,
    TokenUsage,
)
from vector.providers.base import Provider
from vector.providers.capabilities import CapabilityClaim, Evidence, EvidenceKind, Level, Role
from vector.router import (
    BudgetExceeded,
    BudgetManager,
    LocalityConfig,
    ModelRouter,
    RouteRequest,
    RoutingError,
    RoutingPolicy,
    TaskCategory,
    build_candidates,
    evaluate,
)
from vector.router.candidates import parse_params_b
from vector.router.policy import local_limit, usd_to_micros
from vector.router.service import input_token_bound

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
FAKE_PRICE_SOURCE = "https://example.invalid/test-fixture-price-sheet"  # not a real price


def run[R](coro: Coroutine[Any, Any, R]) -> R:
    return asyncio.run(coro)


def claim(role: Role, level: int) -> CapabilityClaim:
    return CapabilityClaim(
        role=role,
        level=Level(level),
        evidence=Evidence(
            kind=EvidenceKind.USER_DECLARED, source="tests/test_router.py", verified_on=NOW.date()
        ),
    )


def model(
    provider: str,
    mid: str,
    roles: dict[Role, int],
    *,
    price: tuple[str, str] | None = None,
    context: int | None = 100_000,
    max_out: int | None = 8192,
    details: dict[str, str] | None = None,
) -> ModelInfo:
    return ModelInfo(
        provider=provider,
        id=mid,
        context_window=context,
        max_output_tokens=max_out,
        details=details or {},
        pricing=Pricing(
            input_per_mtok=Decimal(price[0]),
            output_per_mtok=Decimal(price[1]),
            source=FAKE_PRICE_SOURCE,
            as_of=date(2026, 12, 1),
        )
        if price
        else None,
        capabilities=tuple(claim(r, lvl) for r, lvl in roles.items()),
    )


Reply = GenerationResult | ProviderError | Callable[[GenerationRequest], GenerationResult]


class FakeProvider(Provider):
    kind = "fake"

    def __init__(self, pid: str, replies: list[Reply] | None = None) -> None:
        self.id = pid
        self.replies = replies or []
        self.calls: list[GenerationRequest] = []

    async def generate(self, request: GenerationRequest) -> GenerationResult:
        self.calls.append(request)
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, ProviderError):
            raise reply
        if callable(reply):
            return reply(request)
        return reply

    def stream(self, request: GenerationRequest) -> Any:
        raise NotImplementedError

    async def list_models(self) -> list[ModelInfo]:
        return []

    async def health(self) -> HealthStatus:
        return HealthStatus(provider=self.id, state="available")

    def describe(self) -> dict[str, Any]:
        return {"id": self.id, "kind": self.kind, "local": False}


def ok(pid: str, model_id: str, inp: int | None = 1000, out: int | None = 500) -> Reply:
    return GenerationResult(
        provider=pid,
        model=model_id,
        text="done",
        stop_reason="end_turn",
        usage=TokenUsage(input_tokens=inp, output_tokens=out),
    )


def fail(kind: ErrorKind, pid: str = "x") -> ProviderError:
    return ProviderError(kind, f"simulated {kind.value}", provider=pid)


PAID = RoutingPolicy(
    paid_spending_enabled=True,
    per_request_micros=usd_to_micros("0.50"),
    daily_micros=usd_to_micros("1.00"),
    monthly_micros=usd_to_micros("5.00"),
    local_max_params_b=3.0,
    local_limit_basis="test",
)
LOCALITY = LocalityConfig({"local": (True, "test loopback endpoint")})

# A small, varied catalog. Prices are fixtures (USD per million tokens), not real prices.
CATALOG = [
    model("alpha", "a-general-std", {Role.GENERAL: 2, Role.FAST: 2}, price=("1", "4")),
    model("alpha", "a-flagship", {Role.GENERAL: 3, Role.PROGRAMMING: 3}, price=("10", "40")),
    model("alpha", "a-quick", {Role.FAST: 3, Role.GENERAL: 1}, price=("0.5", "1")),
    model("beta", "b-reasoner", {Role.REASONING_ADVANCED: 3, Role.GENERAL: 3}, price=("5", "20")),
    model("beta", "b-general-std", {Role.GENERAL: 2}, price=("1", "4")),
    model("beta", "super-coder-math-vision", {Role.GENERAL: 1}, price=("1", "1")),
    model("gamma", "g-unpriced", {Role.GENERAL: 2}),
    model(
        "local",
        "l-small",
        {Role.GENERAL: 2, Role.LOCAL_LIGHT: 1},
        details={"parameter_size": "1.5B"},
    ),
]


@pytest.fixture
def db(tmp_path: Path) -> Iterator[Database]:
    database = Database.open(tmp_path / "router.db")
    yield database
    database.close()


def allow(_actor: str, _provider: str, _model: str) -> None:
    return None


def make_router(
    db: Database,
    providers: list[Provider],
    *,
    policy: RoutingPolicy = PAID,
    catalog: list[ModelInfo] | None = None,
    authorize: Callable[[str, str, str], None] = allow,
    clock: Callable[[], datetime] = lambda: NOW,
) -> ModelRouter:
    registry = ProviderRegistry()
    for p in providers:
        registry.register(p)
    client = ModelClient(registry, ModelCatalog(catalog or CATALOG), authorize=authorize)
    return ModelRouter(client=client, store=db, policy=policy, locality=LOCALITY, clock=clock)


def all_providers() -> list[Provider]:
    return [FakeProvider(p, [ok(p, "m")]) for p in ("alpha", "beta", "gamma", "local")]


def public(task: TaskCategory, **kw: Any) -> RouteRequest:
    return RouteRequest(task=task, privacy="public", **kw)


def codes(ev: Any, provider: str, mid: str) -> set[str]:
    for r in ev.rejected:
        if (r.provider, r.model) == (provider, mid):
            return {x.code for x in r.reasons}
    return set()


MSG = (ChatMessage(role="user", content="hello"),)


# ---- selection ----------------------------------------------------------------------------


def test_selects_by_category_and_level_without_over_provisioning(db: Database) -> None:
    router = make_router(db, all_providers())
    general = router.evaluate(public(TaskCategory.GENERAL, complexity="medium"))
    assert general.selected is not None
    # level-2 general models win over level-3 flagships (no over-provisioning); the cheaper
    # worst case wins next, then the stable provider/model tie-break.
    assert (general.selected.provider, general.selected.model) == ("local", "l-small")
    gen_cloud = router.evaluate(public(TaskCategory.GENERAL, complexity="medium"))
    assert gen_cloud == general  # deterministic

    reasoning = router.evaluate(public(TaskCategory.REASONING, complexity="high"))
    assert reasoning.selected and reasoning.selected.model == "b-reasoner"
    assert "declares reasoning_advanced level 3" in reasoning.reason

    code = router.evaluate(public(TaskCategory.PROGRAMMING, complexity="high"))
    assert code.selected and code.selected.model == "a-flagship"

    quick = router.evaluate(public(TaskCategory.QUICK, complexity="high"))
    assert quick.selected and quick.selected.model == "a-quick"

    accurate = router.evaluate(public(TaskCategory.GENERAL, complexity="low", accuracy="high"))
    assert accurate.selected and accurate.selected.level == Level.ADVANCED


def test_capabilities_come_only_from_declarations_never_names(db: Database) -> None:
    router = make_router(db, all_providers())
    for task in (TaskCategory.PROGRAMMING, TaskCategory.MATH_SCIENCE, TaskCategory.VISION):
        ev = router.evaluate(public(task, complexity="low"))
        # "super-coder-math-vision" only declares general level 1
        assert "missing_capability" in codes(ev, "beta", "super-coder-math-vision")
    math = router.evaluate(public(TaskCategory.MATH_SCIENCE, complexity="low"))
    assert math.status == "no_eligible_model" and math.selected is None
    assert "missing_capability" in math.reason
    extra = router.evaluate(public(TaskCategory.GENERAL, extra_roles=(Role.VISION,)))
    assert extra.status == "no_eligible_model"


def test_context_and_output_constraints(db: Database) -> None:
    catalog = [
        *CATALOG,
        model("alpha", "a-no-context", {Role.GENERAL: 2}, price=("1", "1"), context=None),
        model("alpha", "a-small-out", {Role.GENERAL: 2}, price=("1", "1"), max_out=256),
    ]
    router = make_router(db, all_providers(), catalog=catalog)
    ev = router.evaluate(public(TaskCategory.GENERAL, input_tokens=99_500, max_output_tokens=1000))
    assert "context_exceeded" in codes(ev, "alpha", "a-general-std")
    assert "context_unknown" in codes(ev, "alpha", "a-no-context")
    ev = router.evaluate(public(TaskCategory.GENERAL, max_output_tokens=1000))
    assert "output_exceeded" in codes(ev, "alpha", "a-small-out")
    capped = router.evaluate(public(TaskCategory.GENERAL, max_output_tokens=9000))
    assert capped.status == "no_eligible_model"
    assert all("output_cap" in {x.code for x in r.reasons} for r in capped.rejected)


def test_decisions_are_deterministic_regardless_of_input_order(db: Database) -> None:
    router = make_router(db, all_providers())
    candidates = router.candidates()
    request = public(TaskCategory.GENERAL, complexity="high")
    first = evaluate(request, candidates, PAID)
    for seed in range(5):
        shuffled = list(candidates)
        random.Random(seed).shuffle(shuffled)  # noqa: S311 - test ordering only
        assert evaluate(request, shuffled, PAID) == first


# ---- availability -------------------------------------------------------------------------


def test_unconfigured_and_unhealthy_providers_are_rejected(db: Database) -> None:
    router = make_router(db, [FakeProvider("alpha", [ok("alpha", "m")])])
    ev = router.evaluate(public(TaskCategory.REASONING, complexity="high"))
    assert ev.status == "no_eligible_model"
    assert "not_configured" in codes(ev, "beta", "b-reasoner")

    router.client.registry._health["alpha"] = HealthStatus(
        provider="alpha", state="unavailable", checked_at=NOW - timedelta(seconds=5)
    )
    ev = router.evaluate(public(TaskCategory.GENERAL))
    assert "provider_unavailable" in codes(ev, "alpha", "a-general-std")
    # stale health results stop counting after the failure TTL
    router.client.registry._health["alpha"] = HealthStatus(
        provider="alpha", state="unavailable", checked_at=NOW - timedelta(hours=1)
    )
    ev = router.evaluate(public(TaskCategory.GENERAL))
    assert "provider_unavailable" not in codes(ev, "alpha", "a-general-std")


def test_app_without_providers_routes_to_a_clear_failure(ctx: AppContext) -> None:
    ev = ctx.router.evaluate(RouteRequest(task=TaskCategory.GENERAL, privacy="public"))
    assert ev.status == "no_eligible_model" and ev.selected is None
    assert all("not_configured" in {x.code for x in r.reasons} for r in ev.rejected)
    with pytest.raises(RoutingError) as exc:
        run(ctx.router.generate(RouteRequest(task=TaskCategory.GENERAL), MSG))
    assert exc.value.code == "no_eligible_model"
    record = ctx.router.decision(exc.value.decision_id)
    assert record is not None and record.outcome == "failed"


# ---- privacy and locality -----------------------------------------------------------------


def test_privacy_restricts_where_data_may_go(db: Database) -> None:
    router = make_router(db, all_providers())
    personal = router.evaluate(RouteRequest(task=TaskCategory.GENERAL, complexity="medium"))
    assert personal.selected and personal.selected.local  # default privacy is personal
    assert "privacy" in codes(personal, "alpha", "a-general-std")

    confidential = router.evaluate(
        RouteRequest(task=TaskCategory.GENERAL, complexity="high", privacy="confidential")
    )
    assert confidential.status == "no_eligible_model"  # no local model is advanced

    trusted = make_router(db, all_providers(), policy=_with(PAID, personal_providers=("beta",)))
    ev = trusted.evaluate(RouteRequest(task=TaskCategory.GENERAL, complexity="high"))
    assert ev.selected and ev.selected.provider == "beta"
    assert "privacy" in codes(ev, "alpha", "a-flagship")


def test_local_models_respect_hardware_and_unknown_size(db: Database) -> None:
    catalog = [
        model("local", "l-small", {Role.GENERAL: 2}, details={"parameter_size": "1.5B"}),
        model("local", "l-big", {Role.GENERAL: 2}, details={"parameter_size": "7B"}),
        model("local", "l-unknown", {Role.GENERAL: 2}),
    ]
    router = make_router(db, all_providers(), catalog=catalog)
    ev = router.evaluate(RouteRequest(task=TaskCategory.GENERAL, privacy="confidential"))
    assert ev.selected and ev.selected.model == "l-small"
    assert "local_hardware" in codes(ev, "local", "l-big")
    assert "local_size_unknown" in codes(ev, "local", "l-unknown")
    weak = make_router(
        db, all_providers(), catalog=catalog, policy=_with(PAID, local_max_params_b=0.0)
    )
    assert weak.evaluate(RouteRequest(task=TaskCategory.GENERAL)).status == "no_eligible_model"


def test_local_vs_cloud_preference(db: Database) -> None:
    router = make_router(db, all_providers())
    cloud = router.evaluate(public(TaskCategory.GENERAL, preferred_providers=("beta",)))
    assert cloud.selected and cloud.selected.provider == "beta"
    local = router.evaluate(
        public(TaskCategory.GENERAL, preferred_providers=("beta",), prefer_local=True)
    )
    assert local.selected and local.selected.provider == "beta"  # explicit preference first
    local = router.evaluate(public(TaskCategory.GENERAL, prefer_local=True))
    assert (
        local.selected and local.selected.local and local.selected.cost_eligibility == "free_local"
    )


def test_locality_is_verified_not_assumed(tmp_path: Path) -> None:
    settings = load_settings(
        profile="test",
        data_dir=str(tmp_path),
        openai_compat_base_url="http://127.0.0.1:8080/v1",
    )
    loc = LocalityConfig.from_settings(settings)
    compat = ModelInfo(provider="openai_compat", id="any")
    assert loc.classify(compat)[0] is False  # loopback alone is not enough
    loc = LocalityConfig.from_settings(
        load_settings(
            profile="test",
            data_dir=str(tmp_path),
            openai_compat_base_url="http://127.0.0.1:8080/v1",
            openai_compat_is_local=True,
        )
    )
    assert loc.classify(compat)[0] is True
    with pytest.raises(ConfigError):
        load_settings(
            profile="test",
            data_dir=str(tmp_path),
            openai_compat_base_url="https://api.example.test/v1",
            openai_compat_is_local=True,
        )
    ollama = ModelInfo(provider="ollama", id="qwen2.5:1.5b", local=True)
    assert loc.classify(ollama)[0] is True
    hosted = ModelInfo(provider="ollama", id="big:cloud", details={"remote": "ollama.com"})
    assert loc.classify(hosted) == (False, "provider reports a hosted (remote) model")
    remote_ollama = LocalityConfig.from_settings(
        load_settings(
            profile="test", data_dir=str(tmp_path), ollama_base_url="https://gpu.example.test"
        )
    )
    assert remote_ollama.classify(ollama)[0] is False
    assert LocalityConfig({}).classify(ModelInfo(provider="anthropic", id="x"))[0] is False


def test_ollama_discovery_marks_hosted_models_remote() -> None:
    from vector.providers.adapters.ollama import OllamaProvider

    tags = {
        "models": [
            {"name": "qwen2.5:1.5b", "details": {"parameter_size": "1.5B"}},
            {
                "name": "gpt-oss:120b-cloud",
                "remote_model": "gpt-oss:120b",
                "remote_host": "https://ollama.com:443",
            },
        ]
    }
    provider = OllamaProvider(
        base_url="http://127.0.0.1:11434",
        transport=httpx.MockTransport(lambda _r: httpx.Response(200, json=tags)),
    )
    found = {m.id: m for m in run(provider.list_models())}
    assert found["qwen2.5:1.5b"].local and found["qwen2.5:1.5b"].details["parameter_size"] == "1.5B"
    assert not found["gpt-oss:120b-cloud"].local and "remote" in found["gpt-oss:120b-cloud"].details


def test_hardware_derived_local_limit() -> None:
    hw = detect()
    assert local_limit(2.0, hw) == (2.0, "configured (local_model_max_params_b)")
    weak = hw.__class__(**{**hw.to_dict(), "mem_available_mb": 900, "local_llm_feasible": False})
    assert local_limit(None, weak)[0] == 0.0
    ok4gb = hw.__class__(**{**hw.to_dict(), "mem_available_mb": 2200, "local_llm_feasible": True})
    assert local_limit(None, ok4gb)[0] == 1.5
    assert parse_params_b("3.2B") == 3.2 and parse_params_b("500M") == 0.5
    assert parse_params_b("large") is None and parse_params_b(None) is None


# ---- cost eligibility ---------------------------------------------------------------------


def test_paid_spending_is_disabled_by_default(db: Database, tmp_path: Path) -> None:
    default = RoutingPolicy.from_settings(
        load_settings(profile="test", data_dir=str(tmp_path)), detect()
    )
    assert default.paid_spending_enabled is False and default.unknown_pricing == "block"
    router = make_router(db, all_providers(), policy=_with(default, local_max_params_b=0.0))
    ev = router.evaluate(public(TaskCategory.GENERAL))
    assert ev.status == "no_eligible_model"
    assert "paid_spending_disabled" in codes(ev, "alpha", "a-general-std")
    assert "paid_spending_disabled" in codes(ev, "gamma", "g-unpriced")


def test_unknown_pricing_is_never_free(db: Database) -> None:
    only_unpriced = [model("gamma", "g-unpriced", {Role.GENERAL: 2})]
    router = make_router(db, all_providers(), catalog=only_unpriced)
    ev = router.evaluate(public(TaskCategory.GENERAL))
    assert "unknown_price_blocked" in codes(ev, "gamma", "g-unpriced")
    capped = router.evaluate(public(TaskCategory.GENERAL, max_cost_usd=Decimal("1")))
    assert "max_cost" in codes(capped, "gamma", "g-unpriced")

    allowed = _with(PAID, unknown_pricing="allow", unknown_pricing_daily_requests=1)
    gamma = FakeProvider("gamma", [ok("gamma", "g-unpriced")])
    router = make_router(db, [gamma], catalog=only_unpriced, policy=allowed)
    ev = router.evaluate(public(TaskCategory.GENERAL))
    assert ev.selected and ev.selected.cost_eligibility == "unknown_price"
    assert ev.selected.worst_case_usd is None
    result = run(router.generate(public(TaskCategory.GENERAL), MSG))
    assert result.model == "g-unpriced"
    # the daily quota for unknown-price requests is now used up
    assert "unknown_price_quota" in codes(
        router.evaluate(public(TaskCategory.GENERAL)), "gamma", "g-unpriced"
    )
    with pytest.raises(RoutingError):
        run(router.generate(public(TaskCategory.GENERAL), MSG))
    assert len(gamma.calls) == 1
    with pytest.raises(ConfigError):
        load_settings(profile="test", unknown_pricing_policy="allow")


def test_per_request_daily_and_monthly_limits_in_routing(db: Database) -> None:
    router = make_router(db, all_providers())
    # a-flagship worst case: 10k in * $10/M + 8k out * $40/M = 0.42 USD
    big = public(
        TaskCategory.PROGRAMMING, complexity="high", input_tokens=10_000, max_output_tokens=8000
    )
    ev = router.evaluate(big)
    assert ev.selected and ev.selected.worst_case_usd == "0.420000"
    tight = make_router(
        db, all_providers(), policy=_with(PAID, per_request_micros=usd_to_micros("0.40"))
    )
    assert "per_request_limit" in codes(tight.evaluate(big), "alpha", "a-flagship")
    capped = router.evaluate(big.model_copy(update={"max_cost_usd": Decimal("0.41")}))
    assert "max_cost" in codes(capped, "alpha", "a-flagship")

    hold = router.budget.reserve(
        decision_id="d",
        provider="alpha",
        model="a-flagship",
        eligibility="priced",
        amount_micros=usd_to_micros("0.50"),
    )
    assert hold is not None
    router.budget.reserve(
        decision_id="d",
        provider="alpha",
        model="a-flagship",
        eligibility="priced",
        amount_micros=usd_to_micros("0.30"),
    )
    assert "daily_budget" in codes(router.evaluate(big), "alpha", "a-flagship")  # 0.20 left
    monthly = make_router(
        db, all_providers(), policy=_with(PAID, monthly_micros=usd_to_micros("1.00"))
    )
    assert "monthly_budget" in codes(monthly.evaluate(big), "alpha", "a-flagship")


# ---- budget reservations ------------------------------------------------------------------


def _budget(
    db: Database, policy: RoutingPolicy = PAID, clock: Callable[[], datetime] = lambda: NOW
) -> BudgetManager:
    return BudgetManager(db, policy, clock=clock)


def test_reservation_limits(db: Database) -> None:
    b = _budget(db)
    with pytest.raises(BudgetExceeded) as exc:
        b.reserve(
            decision_id="d",
            provider="p",
            model="m",
            eligibility="priced",
            amount_micros=usd_to_micros("0.51"),
        )
    assert exc.value.code == "per_request_limit"
    for _ in range(2):
        b.reserve(
            decision_id="d",
            provider="p",
            model="m",
            eligibility="priced",
            amount_micros=usd_to_micros("0.50"),
        )
    with pytest.raises(BudgetExceeded) as exc:
        b.reserve(decision_id="d", provider="p", model="m", eligibility="priced", amount_micros=1)
    assert exc.value.code == "daily_budget"
    assert b.view().remaining_day_micros == 0

    # the next day has a fresh daily budget, but the month keeps counting
    days = [NOW + timedelta(days=i) for i in range(1, 6)]
    for day in days[:4]:
        nb = _budget(db, clock=lambda d=day: d)
        for _ in range(2):
            nb.reserve(
                decision_id="d",
                provider="p",
                model="m",
                eligibility="priced",
                amount_micros=usd_to_micros("0.50"),
            )
    with pytest.raises(BudgetExceeded) as exc:
        _budget(db, clock=lambda: days[4]).reserve(
            decision_id="d", provider="p", model="m", eligibility="priced", amount_micros=1
        )
    assert exc.value.code == "monthly_budget"
    with pytest.raises(BudgetExceeded) as exc:
        _budget(db, policy=RoutingPolicy()).reserve(
            decision_id="d", provider="p", model="m", eligibility="priced", amount_micros=1
        )
    assert exc.value.code == "paid_spending_disabled"
    with pytest.raises(BudgetExceeded) as exc:
        b.reserve(
            decision_id="d",
            provider="p",
            model="m",
            eligibility="unknown_price",
            amount_micros=None,
        )
    assert exc.value.code == "unknown_price_blocked"
    assert (
        b.reserve(
            decision_id="d", provider="l", model="m", eligibility="free_local", amount_micros=0
        )
        is None
    )


def test_reconciliation_settles_actual_cost_and_releases_unused(db: Database) -> None:
    b = _budget(db)
    hold = b.reserve(
        decision_id="d", provider="p", model="m", eligibility="priced", amount_micros=400_000
    )
    assert hold is not None and b.view().remaining_day_micros == 600_000
    s = b.settle(hold, actual_micros=100_000, basis="test")
    assert s.reservation.status == "settled" and s.reservation.settled_micros == 100_000
    assert b.view().remaining_day_micros == 900_000  # the unused 0.30 was given back
    assert b.settle(hold, actual_micros=0, basis="again").overage_micros == 0  # idempotent

    h2 = b.reserve(
        decision_id="d", provider="p", model="m", eligibility="priced", amount_micros=200_000
    )
    assert h2 is not None
    b.release(h2, basis="rate_limited")
    assert b.view().remaining_day_micros == 900_000

    h3 = b.reserve(
        decision_id="d", provider="p", model="m", eligibility="priced", amount_micros=200_000
    )
    assert h3 is not None
    assert b.settle(h3, actual_micros=None, basis="timeout").reservation.settled_micros == 200_000
    h4 = b.reserve(
        decision_id="d", provider="p", model="m", eligibility="priced", amount_micros=100_000
    )
    assert h4 is not None
    over = b.settle(h4, actual_micros=150_000, basis="provider reported more")
    assert over.overage_micros == 50_000 and over.reservation.overage_micros == 50_000
    status = b.status()
    assert status["spent"]["day_usd"] == "0.450000" and status["policy"]["daily_usd"] == "1.000000"


def _race(reserve: Callable[[], object], workers: int) -> tuple[int, list[str]]:
    barrier = threading.Barrier(workers)
    wins: list[object] = []
    refusals: list[str] = []
    lock = threading.Lock()

    def work() -> None:
        barrier.wait()
        try:
            r = reserve()
            with lock:
                wins.append(r)
        except BudgetExceeded as exc:
            with lock:
                refusals.append(exc.code)

    threads = [threading.Thread(target=work) for _ in range(workers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return len(wins), refusals


def test_concurrent_reservations_cannot_exceed_limit_shared_connection(db: Database) -> None:
    b = _budget(db)
    wins, refusals = _race(
        lambda: b.reserve(
            decision_id="d", provider="p", model="m", eligibility="priced", amount_micros=300_000
        ),
        24,
    )
    assert wins == 3 and len(refusals) == 21 and set(refusals) == {"daily_budget"}
    assert b.view().remaining_day_micros == 100_000


def test_concurrent_reservations_cannot_exceed_limit_separate_connections(tmp_path: Path) -> None:
    path = tmp_path / "shared.db"
    Database.open(path).close()
    dbs = [Database.open(path) for _ in range(8)]
    try:
        managers = [_budget(d) for d in dbs]
        local = threading.local()
        lock = threading.Lock()

        def reserve() -> object:
            if not hasattr(local, "m"):
                with lock:
                    local.m = managers.pop()
            return local.m.reserve(
                decision_id="d",
                provider="p",
                model="m",
                eligibility="priced",
                amount_micros=150_000,
            )

        wins, refusals = _race(reserve, 8)
        assert wins == 6 and refusals == ["daily_budget", "daily_budget"]
        assert _budget(dbs[0]).view().remaining_day_micros == 100_000
    finally:
        for d in dbs:
            d.close()


def test_concurrent_unknown_price_quota(db: Database) -> None:
    b = _budget(db, _with(PAID, unknown_pricing="allow", unknown_pricing_daily_requests=2))
    wins, refusals = _race(
        lambda: b.reserve(
            decision_id="d",
            provider="g",
            model="m",
            eligibility="unknown_price",
            amount_micros=None,
        ),
        10,
    )
    assert wins == 2 and set(refusals) == {"unknown_price_quota"}


def test_concurrent_routed_requests_respect_budget(db: Database) -> None:
    # 10 simultaneous routed requests, each with a 0.30 USD worst case, against a 1.00 budget
    async def slow_ok(_r: GenerationRequest) -> GenerationResult:
        await asyncio.sleep(0.01)
        return ok("alpha", "a-flagship")  # type: ignore[return-value]

    class Slow(FakeProvider):
        async def generate(self, request: GenerationRequest) -> GenerationResult:
            self.calls.append(request)
            return await slow_ok(request)

    alpha = Slow("alpha", [])
    catalog = [model("alpha", "a-flagship", {Role.PROGRAMMING: 3}, price=("0", "75"))]
    router = make_router(db, [alpha], catalog=catalog)
    req = public(TaskCategory.PROGRAMMING, complexity="high", max_output_tokens=4000)

    async def many() -> list[object]:
        return await asyncio.gather(
            *(router.generate(req, MSG) for _ in range(10)), return_exceptions=True
        )

    results = run(many())
    succeeded = [r for r in results if not isinstance(r, BaseException)]
    failed = [r for r in results if isinstance(r, RoutingError)]
    # reservations are checked atomically: at most 3 x 0.30 fit in 1.00; the rest are
    # refused before any provider call. Actual usage (500 out x $75/M = 0.0375) is reconciled.
    assert len(succeeded) + len(failed) == 10
    assert len(alpha.calls) == len(succeeded) >= 3
    status = router.budget.status()
    assert Decimal(status["spent"]["day_usd"]) <= Decimal("1.00")


# ---- execution, fallback and Guardian -----------------------------------------------------


def test_generate_reserves_calls_and_reconciles(db: Database) -> None:
    alpha = FakeProvider("alpha", [ok("alpha", "a-general-std", 1000, 500)])
    router = make_router(db, [alpha], catalog=CATALOG[:1])
    result = run(router.generate(public(TaskCategory.GENERAL, max_output_tokens=1000), MSG))
    assert (result.provider, result.model) == ("alpha", "a-general-std")
    assert alpha.calls[0].max_tokens == 1000 and alpha.calls[0].model == "a-general-std"
    attempt = result.attempts[0]
    # reserved worst case: (bound input) * $1/M + 1000 * $4/M; settled: 1000*$1/M + 500*$4/M
    assert attempt["status"] == "ok" and attempt["budget"] == "settled"
    assert attempt["cost_usd"] == "0.003000"
    assert router.budget.status()["spent"]["day_usd"] == "0.003000"
    record = router.decision(result.decision_id)
    assert record is not None and record.outcome == "succeeded" and not record.dry_run
    assert record.detail["attempts"][0]["usage"]["input_tokens"] == 1000


def test_input_bound_is_computed_from_content() -> None:
    msgs = (ChatMessage(role="user", content="مرحبا"),)  # 10 UTF-8 bytes
    assert input_token_bound(msgs, None) == 8 + 10 + 8
    assert input_token_bound(msgs, "sys") == 8 + 10 + 8 + 3


def test_fallback_on_provider_failure_keeps_requirements(db: Database) -> None:
    alpha = FakeProvider("alpha", [fail(ErrorKind.OVERLOADED, "alpha")])
    beta = FakeProvider("beta", [ok("beta", "b-general-std")])
    router = make_router(db, [alpha, beta])
    result = run(router.generate(public(TaskCategory.GENERAL, complexity="medium"), MSG))
    assert (result.provider, result.model) == ("beta", "b-general-std")
    first, second = result.attempts
    assert first["error_kind"] == "overloaded" and first["budget"] == "released"
    assert second["status"] == "ok"
    record = router.decision(result.decision_id)
    assert (
        record is not None and record.detail["fallbacks"][0]["selected"]["model"] == "b-general-std"
    )
    # the failed provider is avoided for later requests until the failure TTL passes
    ev = router.evaluate(public(TaskCategory.GENERAL))
    assert "provider_unavailable" in codes(ev, "alpha", "a-general-std")


def test_fallback_never_downgrades_quality(db: Database) -> None:
    catalog = [
        model("alpha", "a-flagship", {Role.PROGRAMMING: 3}, price=("1", "1")),
        model("beta", "b-coder-std", {Role.PROGRAMMING: 2}, price=("1", "1")),
    ]
    alpha = FakeProvider("alpha", [fail(ErrorKind.SERVER, "alpha")])
    beta = FakeProvider("beta", [ok("beta", "b-coder-std")])
    router = make_router(db, [alpha, beta], catalog=catalog)
    with pytest.raises(RoutingError) as exc:
        run(router.generate(public(TaskCategory.PROGRAMMING, complexity="high"), MSG))
    assert exc.value.code == "fallback_exhausted" and beta.calls == []
    record = router.decision(exc.value.decision_id)
    assert record is not None and record.outcome == "failed"
    # server errors may have been billed: the hold is charged, not released
    assert record.detail["attempts"][0]["budget"] == "settled"


def test_private_data_is_not_moved_to_another_provider(db: Database) -> None:
    policy = _with(PAID, personal_providers=("alpha", "beta"))
    catalog = [
        model("alpha", "a-one", {Role.GENERAL: 2}, price=("1", "1")),
        model("alpha", "a-two", {Role.GENERAL: 2}, price=("2", "2")),
        model("beta", "b-one", {Role.GENERAL: 2}, price=("1", "1")),
    ]
    alpha = FakeProvider("alpha", [fail(ErrorKind.NOT_FOUND, "alpha"), ok("alpha", "a-two")])
    beta = FakeProvider("beta", [ok("beta", "b-one")])
    router = make_router(db, [alpha, beta], catalog=catalog, policy=policy)
    result = run(router.generate(RouteRequest(task=TaskCategory.GENERAL), MSG))
    assert (result.provider, result.model) == ("alpha", "a-two")  # same provider only
    assert beta.calls == []

    alpha2 = FakeProvider("alpha", [fail(ErrorKind.UNAVAILABLE, "alpha")])
    router = make_router(
        db, [alpha2, FakeProvider("beta", [ok("beta", "b-one")])], catalog=catalog, policy=policy
    )
    with pytest.raises(RoutingError) as exc:
        run(router.generate(RouteRequest(task=TaskCategory.GENERAL), MSG))
    record = router.decision(exc.value.decision_id)
    assert record is not None
    rejected = record.detail["fallbacks"][-1]["rejected"]
    assert any(
        r["provider"] == "beta"
        and any(x["code"] == "cross_provider_fallback" for x in r["reasons"])
        for r in rejected
    )
    beta3 = FakeProvider("beta", [ok("beta", "b-one")])
    router = make_router(
        db,
        [FakeProvider("alpha", [fail(ErrorKind.UNAVAILABLE, "alpha")]), beta3],
        catalog=catalog,
        policy=policy,
    )
    allowed = RouteRequest(task=TaskCategory.GENERAL, allow_cross_provider_fallback=True)
    assert run(router.generate(allowed, MSG)).provider == "beta"


def test_remaining_budget_filters_candidates_at_the_same_level(db: Database) -> None:
    catalog = [
        model("alpha", "a-low", {Role.GENERAL: 2}, price=("0", "100")),
        model("alpha", "a-high", {Role.GENERAL: 2}, price=("0", "200")),
    ]
    router = make_router(db, [FakeProvider("alpha", [ok("alpha", "x")])], catalog=catalog)
    request = public(TaskCategory.GENERAL, max_output_tokens=1000, preferred_providers=())
    for amount in ("0.45", "0.40"):
        router.budget.reserve(
            decision_id="d",
            provider="p",
            model="m",
            eligibility="priced",
            amount_micros=usd_to_micros(amount),
        )
    # worst cases for 1000 output tokens: 0.10 and 0.20; with 0.15 left only a-low fits
    ev = router.evaluate(request)
    assert ev.selected and ev.selected.model == "a-low" and ev.fallbacks == ()
    assert "daily_budget" in codes(ev, "alpha", "a-high")


def test_guardian_refusal_is_final(db: Database, guardian: Guardian) -> None:
    alpha = FakeProvider("alpha", [ok("alpha", "a-general-std")])
    beta = FakeProvider("beta", [ok("beta", "b-general-std")])
    router = make_router(db, [alpha, beta], authorize=guardian_authorizer(guardian))
    with pytest.raises(ProviderError) as exc:
        run(
            router.generate(
                public(TaskCategory.GENERAL, complexity="medium"), MSG, actor="agent:research"
            )
        )
    assert exc.value.kind is ErrorKind.FORBIDDEN
    assert alpha.calls == [] and beta.calls == []  # no fallback around Guardian
    assert guardian.pending()  # the user is asked, the router never decides for them
    record = router.decisions(limit=1)[0]
    assert record.outcome == "refused" and record.detail["attempts"][0]["budget"] == "released"
    assert len(record.detail["attempts"]) == 1
    # the human user is authorized
    assert (
        run(router.generate(public(TaskCategory.GENERAL, complexity="medium"), MSG)).provider
        == "alpha"
    )


def test_invalid_request_and_cancellation_do_not_fall_back(db: Database) -> None:
    alpha = FakeProvider("alpha", [fail(ErrorKind.INVALID_REQUEST, "alpha")])
    beta = FakeProvider("beta", [ok("beta", "b-general-std")])
    router = make_router(db, [alpha, beta])
    with pytest.raises(ProviderError):
        run(router.generate(public(TaskCategory.GENERAL, complexity="medium"), MSG))
    assert beta.calls == []


def test_timeout_charges_full_hold_then_falls_back(db: Database) -> None:
    alpha = FakeProvider("alpha", [fail(ErrorKind.TIMEOUT, "alpha")])
    beta = FakeProvider("beta", [ok("beta", "b-general-std", 10, 10)])
    router = make_router(db, [alpha, beta])
    result = run(
        router.generate(
            public(TaskCategory.GENERAL, complexity="medium", max_output_tokens=1000), MSG
        )
    )
    assert result.provider == "beta" and result.attempts[0]["budget"] == "settled"
    reservations = {r["provider"]: r for r in router.budget.status()["recent"]}
    assert reservations["alpha"]["settled_micros"] == reservations["alpha"]["amount_micros"]


def test_local_route_needs_no_budget(db: Database) -> None:
    local = FakeProvider("local", [ok("local", "l-small", None, None)])
    router = make_router(db, [local], policy=_with(PAID, paid_spending_enabled=False))
    result = run(
        router.generate(RouteRequest(task=TaskCategory.GENERAL, privacy="confidential"), MSG)
    )
    assert result.provider == "local" and result.attempts[0]["reservation"] is None
    assert result.attempts[0]["cost_status"] == "free_local"
    assert router.budget.status()["recent"] == []


# ---- catalog --------------------------------------------------------------------------------


def test_shipped_catalog_claims_are_vendor_documented() -> None:
    catalog = ModelCatalog.load()
    for m in catalog.list():
        assert m.pricing is None  # never invented
        assert m.capabilities
        for c in m.capabilities:
            if m.provider == "gemini":
                # the one owner declaration in the shipped catalog (hosted planning model,
                # owner directive 2026-12-20): it must say so, never pose as a vendor claim
                assert c.evidence.kind is EvidenceKind.USER_DECLARED
                assert c.evidence.source.startswith("owner directive") and c.evidence.note
                continue
            assert c.evidence.kind is EvidenceKind.VENDOR_DOCUMENTED
            assert c.evidence.source.startswith("https://platform.claude.com/")
            assert c.evidence.quote and c.evidence.note
        assert m.claim(Role.MATH_SCIENCE) is None  # not stated by the vendor
        assert m.claim(Role.EMBEDDINGS) is None and m.claim(Role.SPEECH) is None


def test_shipped_catalog_reasoning_roles_and_default_eligibility(tmp_path: Path) -> None:
    """Day 8 reconciliation: Fable declares reasoning_advanced 3; nobody declares math_science;
    by default nothing is eligible because the provider is not configured and paid spending is
    off with no sourced price (not because a declaration is missing)."""
    catalog = ModelCatalog.load()
    reasoning = [m for m in catalog.list() if m.claim(Role.REASONING_ADVANCED) is not None]
    assert [(m.id, int(m.claim(Role.REASONING_ADVANCED).level)) for m in reasoning] == [  # type: ignore[union-attr]
        ("claude-fable-5-2", 3),
        ("gemini-3-flash-preview", 2),  # owner-declared (hosted planning model)
        ("gemini-3.5-flash-lite", 2),
    ]
    assert all(m.claim(Role.MATH_SCIENCE) is None for m in catalog.list())
    from vector.api.app import build_context
    from vector.kernel.config import load_settings

    ctx = build_context(load_settings(profile="edge-lite", data_dir=str(tmp_path)))
    ev = ctx.core.router.evaluate(
        RouteRequest(task=TaskCategory.REASONING, complexity="high", privacy="public")
    )
    assert ev.selected is None
    fable = next(r for r in ev.rejected if r.model == "claude-fable-5-2")
    codes = {r.code for r in fable.reasons}
    assert codes == {"not_configured", "paid_spending_disabled"}  # no capability rejection


def test_local_catalog_declarations(tmp_path: Path) -> None:
    local = tmp_path / "models.local.yaml"
    local.write_text(
        """
models:
- provider: ollama
  id: qwen2.5:1.5b
  context_window: 32768
  max_output_tokens: 4096
  details: {parameter_size: 1.5B}
  capabilities:
  - role: general
    level: 1
    evidence: {kind: user_declared, source: my own tests, verified_on: 2026-12-01}
- provider: anthropic
  id: claude-haiku-5-5
  capabilities:
  - role: math_science
    level: 1
    evidence: {kind: user_declared, source: owner, verified_on: 2026-12-01}
""",
        encoding="utf-8",
    )
    catalog = ModelCatalog.load(local_path=local)
    qwen = catalog.get("ollama", "qwen2.5:1.5b")
    assert qwen is not None and qwen.claim(Role.GENERAL) is not None
    haiku = catalog.get("anthropic", "claude-haiku-5-5")
    assert haiku is not None and haiku.claim(Role.MATH_SCIENCE) is not None
    assert haiku.claim(Role.FAST) is not None  # shipped claims kept
    assert haiku.context_window == 1_000_000

    from vector.kernel.errors import RegistryError

    local.write_text(
        "models:\n- provider: x\n  id: y\n  capabilities:\n  - role: general\n    level: 2\n"
        "    evidence: {kind: vendor_documented, source: http://insecure, verified_on: 2026-12-01}\n",
        encoding="utf-8",
    )
    with pytest.raises(RegistryError):
        ModelCatalog.load(local_path=local)
    local.write_text(
        "models:\n- provider: x\n  id: y\n  capabilities:\n  - role: general\n    level: 2\n",
        encoding="utf-8",
    )
    with pytest.raises(RegistryError):  # a claim without evidence is invalid
        ModelCatalog.load(local_path=local)


def test_discovered_models_have_no_capabilities_until_declared(db: Database) -> None:
    catalog = ModelCatalog([])
    catalog.merge_discovered(
        "local",
        [
            ModelInfo(
                provider="local",
                id="mystery-genius-70b",
                local=True,
                source="discovered",
                context_window=8192,
                max_output_tokens=2048,
                details={"parameter_size": "1B"},
            )
        ],
    )
    registry = ProviderRegistry()
    registry.register(FakeProvider("local", [ok("local", "x")]))
    cands = build_candidates(catalog, registry, LOCALITY, now=NOW)
    ev = evaluate(RouteRequest(task=TaskCategory.GENERAL, complexity="low"), cands, PAID)
    assert ev.status == "no_eligible_model"
    assert "missing_capability" in codes(ev, "local", "mystery-genius-70b")


# ---- settings, API ------------------------------------------------------------------------


def test_budget_settings_validation(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        load_settings(profile="test", data_dir=str(tmp_path), budget_per_request_usd=5.0)
    s = load_settings(profile="test", data_dir=str(tmp_path))
    assert s.paid_spending_enabled is False and s.unknown_pricing_policy == "block"
    assert s.router_personal_providers == []


def test_router_api(client: TestClient, auth: dict[str, str]) -> None:
    body = {"task": "general", "privacy": "public", "max_output_tokens": 512}
    assert client.post(f"{API}/router/route", json=body).status_code == 401
    assert client.get(f"{API}/router/budget").status_code == 401
    r = client.post(f"{API}/router/route", json=body, headers=auth)
    assert r.status_code == 200
    decision = r.json()
    assert decision["dry_run"] is True and decision["outcome"] == "dry_run"
    assert decision["status"] == "no_eligible_model"  # no provider configured
    assert decision["detail"]["evaluation"]["rejected"]
    listed = client.get(f"{API}/router/decisions", headers=auth).json()["items"]
    assert listed[0]["id"] == decision["id"] and "detail" not in listed[0]
    one = client.get(f"{API}/router/decisions/{decision['id']}", headers=auth).json()
    assert one["reason"] == decision["reason"]
    assert client.get(f"{API}/router/decisions/nope", headers=auth).status_code == 404
    assert (
        client.post(f"{API}/router/route", json={"task": "telepathy"}, headers=auth).status_code
        == 422
    )
    budget = client.get(f"{API}/router/budget", headers=auth).json()
    assert budget["policy"]["paid_spending_enabled"] is False
    assert budget["spent"]["day_usd"] == "0.000000"
    roles = client.get(f"{API}/router/roles", headers=auth).json()
    by_role = {r["role"]: r for r in roles["items"]}
    assert by_role["math_science"]["declared_by"] == []
    assert {c["model"] for c in by_role["reasoning_advanced"]["declared_by"]} == {
        "claude-fable-5-2",
        "gemini-3.5-flash-lite",
        "gemini-3-flash-preview",
    }
    text = str(budget) + str(roles) + str(decision)
    assert "sk-" not in text and "api_key" not in text


def _with(policy: RoutingPolicy, **changes: Any) -> RoutingPolicy:
    from dataclasses import replace

    return replace(policy, **changes)


def test_reservation_is_authoritative_when_the_view_is_stale(db: Database) -> None:
    # Another request may spend between evaluation and reservation. The atomic reservation
    # is the authority: it refuses, and the router moves to the next model of equal level.
    from vector.router import BudgetView

    catalog = [
        model("alpha", "a-low", {Role.GENERAL: 2}, price=("0", "100")),
        model("alpha", "a-high", {Role.GENERAL: 2}, price=("0", "200")),
    ]
    alpha = FakeProvider("alpha", [ok("alpha", "a-high", 0, 0)])
    router = make_router(db, [alpha], catalog=catalog)
    for amount in ("0.50", "0.42"):
        router.budget.reserve(
            decision_id="d",
            provider="p",
            model="m",
            eligibility="priced",
            amount_micros=usd_to_micros(amount),
        )
    stale = BudgetView(
        remaining_day_micros=10**9,
        remaining_month_micros=10**9,
        unknown_price_requests_left_today=0,
    )
    router.budget.view = lambda: stale  # type: ignore[method-assign]
    with pytest.raises(RoutingError) as exc:
        run(router.generate(public(TaskCategory.GENERAL, max_output_tokens=1000), MSG))
    record = router.decision(exc.value.decision_id)
    assert record is not None
    assert [a["status"] for a in record.detail["attempts"]] == ["budget_refused", "budget_refused"]
    assert {a["code"] for a in record.detail["attempts"]} == {"daily_budget"}
    assert alpha.calls == []  # nothing was sent without a reservation


def test_cancellation_charges_the_full_hold(db: Database) -> None:
    class Hangs(FakeProvider):
        entered: asyncio.Event

        async def generate(self, request: GenerationRequest) -> GenerationResult:
            self.calls.append(request)
            self.entered.set()
            await asyncio.Event().wait()
            raise AssertionError("unreachable")

    alpha = Hangs("alpha", [])
    router = make_router(db, [alpha], catalog=CATALOG[:1])

    async def cancel_it() -> None:
        alpha.entered = asyncio.Event()
        task = asyncio.create_task(router.generate(public(TaskCategory.GENERAL), MSG))
        await alpha.entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    run(cancel_it())
    (held,) = router.budget.status()["recent"]
    assert held["status"] == "settled" and held["settled_micros"] == held["amount_micros"]
    assert router.decisions(limit=1)[0].outcome == "failed"


def test_hidden_reasoning_is_switched_only_for_models_that_declare_it(db: Database) -> None:
    switchable = model("alpha", "a-general-std", {Role.GENERAL: 2}, price=("1", "4"))
    switchable = switchable.model_copy(update={"thinking_switch": True})
    plain = model("beta", "b-general-std", {Role.GENERAL: 2}, price=("1", "4"))
    for info, expect in ((switchable, False), (plain, None)):
        p = FakeProvider(info.provider, [ok(info.provider, info.id)])
        router = make_router(db, [p], catalog=[info])
        out = run(router.generate(public("general", thinking=False), MSG))
        assert p.calls[0].thinking is expect
        assert out.attempts[0].get("thinking") is expect
        # the default never sends the switch
        p.replies = [ok(info.provider, info.id)]
        run(router.generate(public("general"), MSG))
        assert p.calls[1].thinking is None
