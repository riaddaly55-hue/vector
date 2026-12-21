"""Gemini provider and the owner-authorized free tier (offline: httpx.MockTransport and fake
providers; no network and no real key).

Covers the adapter's wire format and quota handling, the router's ``owner_free_tier`` cost
eligibility, fallback from a quota-exhausted Gemini to the local model, and the Guardian audit
of external model calls.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from tests.test_providers import Mock, req, run
from tests.test_router import FakeProvider, fail, make_router, model, ok
from vector.api.app import guardian_authorizer
from vector.guardian import Guardian
from vector.guardian.audit import AuditLog
from vector.kernel.config import Settings, load_settings
from vector.kernel.events import EventBus
from vector.persistence import Database
from vector.providers import ChatMessage, ErrorKind, ModelCatalog, ProviderError, ProviderRegistry
from vector.providers.adapters.gemini import GeminiProvider, quota_detail, serving_schema
from vector.providers.capabilities import Role
from vector.router import LocalityConfig, RouteRequest, RoutingPolicy, TaskCategory

FAKE_GEMINI_KEY = "gm-test-FAKE0000000000000000000"
BASE = "https://gemini.example.test/v1beta/openai"
PATH = "/v1beta/openai/chat/completions"
MSG = [ChatMessage(role="user", content="plan")]


def gemini(mock: Mock) -> GeminiProvider:
    return GeminiProvider(base_url=BASE, secret=SecretStr(FAKE_GEMINI_KEY), **mock.kwargs())


def exhausted(quota_id: str, delay: str | None = "33s", *, as_list: bool = True) -> Any:
    details: list[dict[str, Any]] = [
        {
            "@type": "type.googleapis.com/google.rpc.QuotaFailure",
            "violations": [{"quotaId": quota_id}],
        }
    ]
    if delay:
        details.append({"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": delay})
    body = {
        "error": {
            "code": 429,
            "message": "You exceeded your current quota.",
            "status": "RESOURCE_EXHAUSTED",
            "details": details,
        }
    }
    return [body] if as_list else body


COMPLETION = {
    "id": "x",
    "object": "chat.completion",
    "model": "gemini-3.5-flash-lite",
    "choices": [
        {"index": 0, "message": {"role": "assistant", "content": "{}"}, "finish_reason": "stop"}
    ],
    "usage": {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15},
}


# ---- adapter ------------------------------------------------------------------------------


def test_body_uses_reasoning_effort_and_drops_unsupported_fields() -> None:
    mock = Mock({("POST", PATH): [httpx.Response(200, json=COMPLETION)]})
    p = gemini(mock)
    result = run(p.generate(req(model="gemini-3.5-flash-lite", thinking=False, deterministic=True)))
    assert result.text == "{}" and result.usage.input_tokens == 12
    body = json.loads(mock.requests[0].content)
    assert body["reasoning_effort"] == "low"
    assert "chat_template_kwargs" not in body and "seed" not in body
    assert body["temperature"] == 0
    assert mock.requests[0].headers["authorization"] == f"Bearer {FAKE_GEMINI_KEY}"
    run(p.generate(req(model="gemini-3.5-flash-lite", thinking=True)))
    assert json.loads(mock.requests[1].content)["reasoning_effort"] == "medium"
    run(p.generate(req(model="gemini-3.5-flash-lite")))
    assert "reasoning_effort" not in json.loads(mock.requests[2].content)


def test_schema_bounds_are_dropped_before_sending() -> None:
    """Gemini refuses schemas with many bounded strings/arrays ("too many states"); the adapter
    sends the structure and enums without the bounds (callers validate the reply)."""
    from vector.missions.dynamic import plan_schema

    schema = plan_schema(["math.solve", "science.statistics"], ["mathematics", "verification"])
    mock = Mock({("POST", PATH): [httpx.Response(200, json=COMPLETION)]})
    run(gemini(mock).generate(req(model="gemini-3.5-flash-lite", response_schema=schema)))
    sent = json.loads(mock.requests[0].content)["response_format"]["json_schema"]["schema"]
    text = json.dumps(sent)
    assert "maxLength" not in text and "maxItems" not in text
    assert sent["required"] == schema["required"] and "maxLength" in json.dumps(schema)
    assert serving_schema({"enum": ["a"], "items": [{"minItems": 1}]}) == {
        "enum": ["a"],
        "items": [{}],
    }


def test_quota_detail_reads_scope_and_retry_delay() -> None:
    assert quota_detail(exhausted("GenerateRequestsPerDayPerProjectPerModel-FreeTier")) == (
        "daily",
        33.0,
    )
    assert quota_detail(exhausted("GenerateRequestsPerMinutePerProjectPerModel", "7s")) == (
        "minute",
        7.0,
    )
    assert quota_detail({"error": {"message": "x"}}) == (None, None)
    assert quota_detail("not json") == (None, None)


def test_daily_quota_exhaustion_is_not_retried() -> None:
    body = exhausted("GenerateRequestsPerDayPerProjectPerModel-FreeTier")
    mock = Mock({("POST", PATH): [httpx.Response(429, json=body)]})
    with pytest.raises(ProviderError) as exc:
        run(gemini(mock).generate(req(model="gemini-3.5-flash-lite")))
    e = exc.value
    assert e.kind is ErrorKind.RATE_LIMITED and e.code == "quota_exhausted_daily"
    assert e.retryable is False and len(mock.requests) == 1 and mock.sleeps == []


def test_minute_rate_limit_waits_for_the_servers_delay() -> None:
    body = exhausted("GenerateRequestsPerMinutePerProjectPerModel-FreeTier", "2s", as_list=False)
    mock = Mock(
        {("POST", PATH): [httpx.Response(429, json=body), httpx.Response(200, json=COMPLETION)]}
    )
    result = run(gemini(mock).generate(req(model="gemini-3.5-flash-lite")))
    assert result.text == "{}" and len(mock.requests) == 2
    assert mock.sleeps and mock.sleeps[0] == pytest.approx(2.0)


@pytest.mark.parametrize(
    ("status", "body", "kind"),
    [
        (401, [{"error": {"code": 401, "status": "UNAUTHENTICATED", "message": "bad"}}], "auth"),
        (
            400,
            [
                {
                    "error": {
                        "code": 400,
                        "status": "INVALID_ARGUMENT",
                        "message": "API key not valid",
                    }
                }
            ],
            None,
        ),
        (403, {"error": {"code": 403, "status": "PERMISSION_DENIED", "message": "no"}}, "perm"),
        (404, [{"error": {"code": 404, "status": "NOT_FOUND", "message": "gone"}}], "missing"),
    ],
)
def test_error_bodies_including_list_form(status: int, body: Any, kind: str | None) -> None:
    mock = Mock({("POST", PATH): [httpx.Response(status, json=body)]})
    with pytest.raises(ProviderError) as exc:
        run(gemini(mock).generate(req(model="m")))
    expected = {
        "auth": ErrorKind.AUTHENTICATION,
        "perm": ErrorKind.PERMISSION,
        "missing": ErrorKind.NOT_FOUND,
    }
    if kind is not None:
        assert exc.value.kind is expected[kind]
    assert FAKE_GEMINI_KEY not in str(exc.value)


def test_list_models_strips_prefix_and_describe_never_shows_the_key() -> None:
    listing = {"object": "list", "data": [{"id": "models/gemini-3.5-flash-lite"}, {"x": 1}]}
    mock = Mock({("GET", "/v1beta/openai/models"): [httpx.Response(200, json=listing)]})
    p = gemini(mock)
    assert [m.id for m in run(p.list_models())] == ["gemini-3.5-flash-lite"]
    text = json.dumps(p.describe())
    assert FAKE_GEMINI_KEY not in text and '"kind": "gemini"' in text and "free" in text


def test_registry_and_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("VECTOR_GEMINI_API_KEY", raising=False)
    s = load_settings(profile="test", data_dir=str(tmp_path))
    reg = ProviderRegistry.from_settings(s)
    assert "gemini" not in reg.ids()
    slot = {d["id"]: d for d in reg.describe()}["gemini"]
    assert not slot["configured"] and slot["configure"]
    # the plain GEMINI_API_KEY name is accepted, and the value never appears in a repr
    monkeypatch.setenv("GEMINI_API_KEY", FAKE_GEMINI_KEY)
    s = load_settings(profile="test", data_dir=str(tmp_path))
    assert s.gemini_api_key is not None and FAKE_GEMINI_KEY not in repr(s)
    reg = ProviderRegistry.from_settings(s)
    assert "gemini" in reg.ids()
    assert FAKE_GEMINI_KEY not in json.dumps(reg.describe())
    run(reg.aclose())


def test_shipped_catalog_declares_gemini_without_a_price() -> None:
    cat = ModelCatalog.load()
    lite = cat.get("gemini", "gemini-3.5-flash-lite")
    assert lite is not None and lite.pricing is None
    assert lite.context_window == 1048576 and lite.max_output_tokens == 65536
    claim = lite.claim(Role.GENERAL)
    assert claim is not None and claim.evidence.kind.value == "user_declared"


# ---- router: owner free tier --------------------------------------------------------------

LOCALITY = LocalityConfig({"local": (True, "test loopback endpoint")})
CATALOG = [
    model("gemini", "gemini-3.5-flash-lite", {Role.GENERAL: 2, Role.FAST: 2}),
    model("gemini", "gemini-3-flash-preview", {Role.GENERAL: 2}),
    model("local", "qwen", {Role.GENERAL: 2}, details={"parameter_size": "4B"}),
]
FREE = RoutingPolicy(
    local_max_params_b=8.0,
    local_limit_basis="test",
    free_tier_providers=("gemini",),
    free_tier_models=("gemini/gemini-3.5-flash-lite", "gemini/gemini-3-flash-preview"),
    personal_providers=("gemini",),
)


def planning(**kw: Any) -> RouteRequest:
    return RouteRequest(
        task=TaskCategory.GENERAL,
        complexity="medium",
        privacy="personal",
        preferred_providers=("gemini",),
        allow_cross_provider_fallback=True,
        latency="prefer_fast",
        **kw,
    )


def decide(policy: RoutingPolicy, request: RouteRequest, tmp_path: Path) -> Any:
    db = Database.open(tmp_path / f"d{len(list(tmp_path.iterdir()))}.db")
    providers = [FakeProvider("gemini"), FakeProvider("local")]
    router = make_router(db, list(providers), policy=policy, catalog=CATALOG)
    router.locality = LOCALITY
    try:
        return router.evaluate(request)
    finally:
        db.close()


def test_free_tier_is_eligible_only_when_the_owner_lists_the_provider(tmp_path: Path) -> None:
    ev = decide(FREE, planning(), tmp_path)
    assert ev.selected is not None
    assert (ev.selected.provider, ev.selected.model) == ("gemini", "gemini-3.5-flash-lite")
    assert ev.selected.cost_eligibility == "owner_free_tier"
    assert "owner-authorized free tier" in ev.reason
    # without the owner's listing a null price stays "unknown" and is blocked (paid spending
    # is off), so the request falls to the local model
    ev = decide(
        RoutingPolicy(local_max_params_b=8.0, personal_providers=("gemini",)), planning(), tmp_path
    )
    assert ev.selected is not None and ev.selected.provider == "local"
    # personal data still may not leave unless the owner trusts the provider for it
    ev = decide(
        RoutingPolicy(
            local_max_params_b=8.0,
            free_tier_providers=("gemini",),
            free_tier_models=FREE.free_tier_models,
        ),
        planning(),
        tmp_path,
    )
    assert ev.selected is not None and ev.selected.provider == "local"


def test_daily_quota_exhaustion_falls_back_to_the_local_model(tmp_path: Path) -> None:
    db = Database.open(tmp_path / "r.db")
    quota = ProviderError(
        ErrorKind.RATE_LIMITED,
        "quota",
        provider="gemini",
        code="quota_exhausted_daily",
        retryable=False,
    )
    gem = FakeProvider("gemini", [quota, quota])
    local = FakeProvider("local", [ok("local", "qwen")])
    router = make_router(db, [gem, local], policy=FREE, catalog=CATALOG)
    router.locality = LOCALITY
    result = run(router.generate(planning(), MSG))
    assert (result.provider, result.model) == ("local", "qwen")
    first, second, third = result.attempts
    assert first["error_kind"] == "rate_limited" and first["model"] == "gemini-3.5-flash-lite"
    # Gemini's quotas are per model: the provider's other model is tried before leaving it
    assert second["error_kind"] == "rate_limited" and second["model"] == "gemini-3-flash-preview"
    assert third["status"] == "ok" and third["cost_status"] == "free_local"
    # both exhausted models are skipped until the failure TTL passes
    ev = router.evaluate(planning())
    assert ev.selected is not None and ev.selected.provider == "local"
    db.close()


def test_a_rate_limit_cools_down_one_model_not_the_provider(tmp_path: Path) -> None:
    """Observed live: a 429 on one Gemini model marked the whole provider down, so planning
    with the other model (own quota) found "no eligible model" for the failure TTL."""
    db = Database.open(tmp_path / "r.db")
    limit = ProviderError(
        ErrorKind.RATE_LIMITED, "rpm", provider="gemini", code="rate_limited_minute"
    )
    gem = FakeProvider("gemini", [limit, ok("gemini", "gemini-3-flash-preview")])
    router = make_router(db, [gem], policy=FREE, catalog=CATALOG)
    router.locality = LOCALITY
    result = run(router.generate(planning(), MSG))
    assert (result.provider, result.model) == ("gemini", "gemini-3-flash-preview")
    ev = router.evaluate(planning())
    assert ev.selected is not None
    assert (ev.selected.provider, ev.selected.model) == ("gemini", "gemini-3-flash-preview")
    db.close()


def test_successful_free_tier_call_is_recorded_as_zero_cost(tmp_path: Path) -> None:
    db = Database.open(tmp_path / "r.db")
    gem = FakeProvider("gemini", [ok("gemini", "gemini-3.5-flash-lite")])
    router = make_router(db, [gem], policy=FREE, catalog=CATALOG)
    router.locality = LOCALITY
    result = run(router.generate(planning(), MSG))
    attempt = result.attempts[-1]
    assert attempt["cost_status"] == "owner_free_tier" and attempt["cost_usd"] == "0.000000"
    assert attempt.get("reservation") is None
    db.close()


def test_offline_gemini_falls_back_too(tmp_path: Path) -> None:
    db = Database.open(tmp_path / "r.db")
    gem = FakeProvider("gemini", [fail(ErrorKind.NETWORK, "gemini")])
    local = FakeProvider("local", [ok("local", "qwen")])
    router = make_router(db, [gem, local], policy=FREE, catalog=CATALOG)
    router.locality = LOCALITY
    result = run(router.generate(planning(), MSG))
    assert result.provider == "local"
    db.close()


# ---- Guardian ---------------------------------------------------------------------------


def test_external_calls_are_audited_as_external(tmp_path: Path) -> None:
    guardian = Guardian(AuditLog(tmp_path / "audit.db"), EventBus(), [tmp_path], 300)
    locality = LocalityConfig({"local": (True, "loopback")})
    authorize = guardian_authorizer(guardian, locality)
    authorize("user:owner", "gemini", "gemini-3.5-flash-lite")
    authorize("user:owner", "local", "qwen")
    records = guardian.audit.recent(10)
    by_tool = {r.action: r.payload for r in records if r.action.startswith("authorize:model:")}
    ext = {c["name"] for c in by_tool["authorize:model:gemini"]["capabilities"]}
    loc = {c["name"] for c in by_tool["authorize:model:local"]["capabilities"]}
    assert ext == {"model.invoke", "model.invoke_external"}
    assert loc == {"model.invoke"}
    assert by_tool["authorize:model:gemini"]["summary"].startswith("invoke external ")
    # agents are not given more autonomy: an agent's external call still needs approval
    with pytest.raises(Exception, match="approval"):
        authorize("agent:planning", "gemini", "gemini-3.5-flash-lite")


def test_settings_field_names() -> None:
    assert "gemini_api_key" in Settings.model_fields
    assert "router_free_tier_providers" in Settings.model_fields
    assert "router_free_tier_models" in Settings.model_fields


def test_only_listed_models_count_as_free_tier(tmp_path: Path) -> None:
    """Owner decision 2026-12-21: the free tier covers named models only. An unlisted Gemini
    model (e.g. one added to the catalog later) is unpriced and stays blocked, so a fallback
    can never reach a model that could be billed if billing were turned on."""
    from dataclasses import replace

    only_lite = replace(FREE, free_tier_models=("gemini/gemini-3.5-flash-lite",))
    db = Database.open(tmp_path / "r.db")
    quota = ProviderError(
        ErrorKind.RATE_LIMITED,
        "quota",
        provider="gemini",
        code="quota_exhausted_daily",
        retryable=False,
    )
    gem = FakeProvider("gemini", [quota, ok("gemini", "gemini-3-flash-preview")])
    local = FakeProvider("local", [ok("local", "qwen")])
    router = make_router(db, [gem, local], policy=only_lite, catalog=CATALOG)
    router.locality = LOCALITY
    ev = router.evaluate(planning())
    preview = next(r for r in ev.rejected if r.model == "gemini-3-flash-preview")
    assert [c.code for c in preview.reasons] == ["paid_spending_disabled"]
    result = run(router.generate(planning(), MSG))
    # flash-lite's quota is gone: the unlisted flash-preview is skipped, the local model answers
    assert (result.provider, result.model) == ("local", "qwen")
    assert [a["model"] for a in result.attempts] == ["gemini-3.5-flash-lite", "qwen"]
    # the provider alone is not enough: no listed model, nothing of Gemini is free
    none = replace(FREE, free_tier_models=())
    assert decide(none, planning(), tmp_path).selected.provider == "local"
    db.close()


def test_a_model_rate_limit_cools_down_for_twenty_seconds_not_the_failure_ttl(
    tmp_path: Path,
) -> None:
    """Live: a per-minute 429 on flash-lite kept it out for 120 s while the other model's daily
    quota was gone, so every mission in those two minutes found no model."""
    from datetime import UTC, datetime, timedelta

    from vector.router.candidates import RATE_LIMIT_TTL_S, build_candidates

    db = Database.open(tmp_path / "r.db")
    gem = FakeProvider("gemini", [])
    router = make_router(db, [gem], policy=FREE, catalog=CATALOG)
    now = datetime.now(UTC)
    key = "gemini/gemini-3.5-flash-lite"

    def failing(age_s: float, kind: str, k: str = key) -> str | None:
        cands = build_candidates(
            router.client.catalog,
            router.client.registry,
            LOCALITY,
            failures={k: (now - timedelta(seconds=age_s), kind)},
            now=now,
        )
        c = next(c for c in cands if c.model.id == "gemini-3.5-flash-lite")
        return c.failing

    assert failing(RATE_LIMIT_TTL_S - 1, "rate_limited") is not None
    assert failing(RATE_LIMIT_TTL_S + 1, "rate_limited") is None
    # a provider-wide failure keeps the full TTL
    assert failing(RATE_LIMIT_TTL_S + 1, "server", "gemini") is not None
    db.close()


def test_a_used_up_daily_quota_keeps_that_model_out_until_the_reset(tmp_path: Path) -> None:
    """flash-lite's daily quota is gone: later requests go straight to flash (its own quota)
    until midnight Pacific, instead of paying a refused call every 20 s."""
    from datetime import UTC, datetime, timedelta

    from vector.router.candidates import seconds_to_quota_reset

    t = [datetime(2026, 12, 21, 14, 0, tzinfo=UTC)]  # 06:00 Pacific (PST, UTC-8)
    assert seconds_to_quota_reset(t[0]) == 18 * 3600
    db = Database.open(tmp_path / "r.db")
    quota = ProviderError(
        ErrorKind.RATE_LIMITED,
        "quota",
        provider="gemini",
        code="quota_exhausted_daily",
        retryable=False,
    )
    gem = FakeProvider("gemini", [quota, ok("gemini", "gemini-3-flash-preview")])
    router = make_router(db, [gem], policy=FREE, catalog=CATALOG, clock=lambda: t[0])
    router.locality = LOCALITY
    result = run(router.generate(planning(), MSG))
    assert (result.provider, result.model) == ("gemini", "gemini-3-flash-preview")
    for later in (timedelta(minutes=5), timedelta(hours=17, minutes=59)):
        t[0] = datetime(2026, 12, 21, 14, 0, tzinfo=UTC) + later
        ev = router.evaluate(planning())
        assert ev.selected is not None and ev.selected.model == "gemini-3-flash-preview"
    t[0] = datetime(2026, 12, 22, 8, 0, 1, tzinfo=UTC)  # just after midnight Pacific
    ev = router.evaluate(planning())
    assert ev.selected is not None and ev.selected.model == "gemini-3.5-flash-lite"
    db.close()


def test_both_daily_quotas_used_up_is_not_reported_as_busy(tmp_path: Path) -> None:
    from vector.core.toolplanner import _busy
    from vector.router.service import RoutingError

    db = Database.open(tmp_path / "r.db")
    quota = ProviderError(
        ErrorKind.RATE_LIMITED,
        "quota",
        provider="gemini",
        code="quota_exhausted_daily",
        retryable=False,
    )
    gem = FakeProvider("gemini", [quota, quota])
    router = make_router(db, [gem], policy=FREE, catalog=CATALOG)
    router.locality = LOCALITY
    with pytest.raises(RoutingError) as info:
        run(router.generate(planning(), MSG))
    msg = f"RoutingError: {info.value}"
    assert "daily_quota_used (2)" in msg and "provider_unavailable" not in msg
    # the planner does not wait 30 s and 60 s for a quota that resets at midnight Pacific
    assert not _busy(msg)
    # a per-minute limit on the other model is still worth the wait
    assert _busy("RoutingError: no eligible model; daily_quota_used (1), provider_unavailable (1)")
    db.close()
