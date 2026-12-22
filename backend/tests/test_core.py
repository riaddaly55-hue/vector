"""Offline tests for the Core Intelligence Engine v0.

Providers are deterministic in-process fakes that stream real ``TextDelta`` events through
the real ModelClient -> ModelRouter -> Core path. No network, no keys. A fake answer is only
ever produced by these test providers; the Core itself never writes model text.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable, Coroutine, Iterator
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from vector.api.app import guardian_authorizer
from vector.core import (
    ChatCommand,
    CoreConfig,
    CoreEngine,
    InvalidTransition,
    TaskState,
    understand,
)
from vector.core.context import ContextManager
from vector.core.lifecycle import TRANSITIONS, check_transition
from vector.guardian import Guardian
from vector.persistence import ConversationService, Database
from vector.persistence.models import (
    ConversationCreate,
    CoreTaskRecord,
    MessageCreate,
    ProjectCreate,
)
from vector.providers import (
    ErrorKind,
    GenerationRequest,
    GenerationResult,
    HealthStatus,
    ModelCatalog,
    ModelClient,
    ModelInfo,
    PersistentUsageSink,
    Pricing,
    ProviderError,
    ProviderRegistry,
    StreamEnd,
    StreamEvent,
    TextDelta,
    TokenUsage,
)
from vector.providers.base import Provider
from vector.providers.capabilities import CapabilityClaim, Evidence, EvidenceKind, Level, Role
from vector.router import LocalityConfig, ModelRouter, RoutingPolicy, TaskCategory
from vector.router.policy import usd_to_micros

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)


def run[R](coro: Coroutine[Any, Any, R]) -> R:
    return asyncio.run(coro)


def claims(**roles: int) -> tuple[CapabilityClaim, ...]:
    ev = Evidence(
        kind=EvidenceKind.USER_DECLARED, source="tests/test_core.py", verified_on=NOW.date()
    )
    return tuple(
        CapabilityClaim(role=Role(r), level=Level(v), evidence=ev) for r, v in roles.items()
    )


def local_model(mid: str = "mock-1", *, window: int = 32_000, **roles: int) -> ModelInfo:
    return ModelInfo(
        provider="local",
        id=mid,
        context_window=window,
        max_output_tokens=4096,
        details={"parameter_size": "0.5B"},
        capabilities=claims(
            **(roles or {"general": 2, "programming": 2, "math_science": 2, "fast": 2})
        ),
    )


def cloud_model(pid: str = "cloud", mid: str = "c-1", **roles: int) -> ModelInfo:
    return ModelInfo(
        provider=pid,
        id=mid,
        context_window=100_000,
        max_output_tokens=4096,
        pricing=Pricing(
            input_per_mtok=Decimal("0"),
            output_per_mtok=Decimal("100"),
            source="https://example.invalid/test-fixture-price",
            as_of=date(2026, 12, 1),
        ),
        capabilities=claims(**(roles or {"general": 2})),
    )


@dataclass
class Script:
    deltas: list[str] = field(default_factory=lambda: ["Hello", " there", "."])
    error_before: ErrorKind | None = None
    fail_after: int | None = None  # raise after this many deltas were sent
    fail_kind: ErrorKind = ErrorKind.NETWORK
    hang_after: int | None = None
    delay: float = 0.0
    usage: tuple[int | None, int | None] = (40, 3)
    stop: str = "end_turn"


class Scripted(Provider):
    kind = "fake"

    def __init__(self, pid: str, *scripts: Script) -> None:
        self.id = pid
        self.scripts = list(scripts) or [Script()]
        self.calls: list[GenerationRequest] = []
        self.hanging = asyncio.Event()

    def _next(self) -> Script:
        return self.scripts.pop(0) if len(self.scripts) > 1 else self.scripts[0]

    async def stream(self, request: GenerationRequest) -> AsyncIterator[StreamEvent]:  # type: ignore[override]
        self.calls.append(request)
        s = self._next()
        if s.error_before is not None:
            raise ProviderError(s.error_before, "simulated failure", provider=self.id)
        for i, d in enumerate(s.deltas):
            if s.fail_after == i:
                raise ProviderError(s.fail_kind, "connection dropped", provider=self.id)
            if s.hang_after == i:
                self.hanging.set()
                await asyncio.Event().wait()
            if s.delay:
                await asyncio.sleep(s.delay)
            yield TextDelta(text=d)
        if s.hang_after == len(s.deltas):
            self.hanging.set()
            await asyncio.Event().wait()
        yield StreamEnd(
            result=GenerationResult(
                provider=self.id,
                model=request.model,
                text="".join(s.deltas),
                stop_reason=s.stop,  # type: ignore[arg-type]
                usage=TokenUsage(input_tokens=s.usage[0], output_tokens=s.usage[1]),
            )
        )

    async def generate(self, request: GenerationRequest) -> GenerationResult:
        raise NotImplementedError

    async def list_models(self) -> list[ModelInfo]:
        return []

    async def health(self) -> HealthStatus:
        return HealthStatus(provider=self.id, state="available")

    def describe(self) -> dict[str, Any]:
        return {"id": self.id, "kind": self.kind, "local": False}


POLICY = RoutingPolicy(
    paid_spending_enabled=True,
    per_request_micros=usd_to_micros("0.50"),
    daily_micros=usd_to_micros("1.00"),
    monthly_micros=usd_to_micros("5.00"),
    local_max_params_b=1.0,
    local_limit_basis="test",
)
LOCALITY = LocalityConfig({"local": (True, "test loopback"), "local2": (True, "test loopback")})


def allow(_a: str, _p: str, _m: str) -> None:
    return None


@dataclass
class Rig:
    db: Database
    core: CoreEngine
    providers: dict[str, Scripted]
    events: list[dict[str, Any]] = field(default_factory=list)

    async def emit(self, event: dict[str, Any]) -> None:
        self.events.append(event)

    def types(self, request_id: str | None = None) -> list[str]:
        return [
            e["type"]
            for e in self.events
            if request_id is None or e.get("request_id") == request_id
        ]

    def send(self, content: str, rid: str, **kw: Any) -> Any:
        return run(self.core.handle(ChatCommand(request_id=rid, content=content, **kw), self.emit))


def make_rig(
    path: Path,
    providers: list[Scripted] | None = None,
    catalog: list[ModelInfo] | None = None,
    *,
    policy: RoutingPolicy = POLICY,
    authorize: Callable[[str, str, str], None] = allow,
    config: CoreConfig | None = None,
    tools: Any = None,
) -> Rig:
    db = Database.open(path)
    providers = providers if providers is not None else [Scripted("local")]
    registry = ProviderRegistry()
    for p in providers:
        registry.register(p)
    client = ModelClient(
        registry,
        ModelCatalog(catalog or [local_model()]),
        authorize=authorize,
        usage_sink=PersistentUsageSink(db),
    )
    router = ModelRouter(client=client, store=db, policy=policy, locality=LOCALITY)
    core = CoreEngine(
        store=db,
        conversations=ConversationService(db),
        router=router,
        locality=LOCALITY,
        config=config or CoreConfig(stream_idle_timeout_s=5, task_timeout_s=10),
        tools=tools,
    )
    return Rig(db, core, {p.id: p for p in providers})


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[Rig]:
    r = make_rig(tmp_path / "core.db")
    yield r
    r.db.close()


def states(rig: Rig, task_id: str) -> list[str]:
    found = rig.core.task(task_id)
    assert found is not None
    return [e.state for e in found[1]]


HAPPY = [
    "received",
    "understanding",
    "context_loading",
    "model_selection",
    "executing",
    "verifying",
    "completed",
]


# ---- understanding --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "language", "task", "intent"),
    [
        (
            "Write a Python function that reverses a list",
            "en",
            TaskCategory.PROGRAMMING,
            "creation",
        ),
        ("اكتب دالة بايثون لترتيب قائمة", "ar", TaskCategory.PROGRAMMING, "creation"),
        ("Solve x^2 - 5x + 6 = 0", "en", TaskCategory.MATH_SCIENCE, "instruction"),
        ("حل المعادلة ٢س + ٣ = ٧", "ar", TaskCategory.MATH_SCIENCE, "instruction"),
        (
            "Compare SQLite and PostgreSQL and analyze the tradeoffs",
            "en",
            TaskCategory.REASONING,
            "analysis",
        ),
        (
            "قارن بين الطاقة الشمسية وطاقة الرياح وحلل الإيجابيات والسلبيات",
            "ar",
            TaskCategory.REASONING,
            "analysis",
        ),
        ("مرحبا، كيف حالك؟", "ar", TaskCategory.GENERAL, "greeting"),
        ("What is the capital of France?", "en", TaskCategory.GENERAL, "question"),
        ("اشرح لي الـ API الخاص بـ FastAPI", "mixed", TaskCategory.PROGRAMMING, "instruction"),
        ("ترجم إلى الإنجليزية: الطقس جميل", "ar", TaskCategory.QUICK, "translation"),
    ],
)
def test_understanding_classifies_arabic_english_and_mixed(
    text: str, language: str, task: TaskCategory, intent: str
) -> None:
    u = understand(text)
    assert (u.language, u.task, u.intent) == (language, task, intent)
    assert u.required_capabilities and u.signals and u.method == "deterministic_rules"


def test_understanding_uses_structure_not_only_keywords() -> None:
    code = "```\nfor i in range(3):\n    print(i)\n```\nwhy?"
    u = understand(code)
    assert u.task is TaskCategory.PROGRAMMING
    assert any("code block" in s.evidence for s in u.signals)
    assert understand("3x + 4 = 19").task is TaskCategory.MATH_SCIENCE  # no keywords at all


def test_understanding_constraints_and_format() -> None:
    u = understand("Explain recursion in 3 sentences, in Arabic please")
    assert u.constraints.max_sentences == 3 and u.constraints.answer_language == "ar"
    u = understand("اعطني قائمة في ٥ نقاط باختصار")
    assert (
        u.constraints.max_items == 5
        and u.constraints.length == "brief"
        and u.output_format == "list"
    )
    assert understand("give me the result as json").output_format == "json"
    assert understand("x", requested_format="table").output_format == "table"
    assert understand("Explain it precisely").constraints.accuracy == "high"


def test_privacy_is_conservative_and_never_silently_lowered() -> None:
    assert understand("What is DNS?").privacy == "personal"  # default
    assert understand("What is DNS?", requested_privacy="public").privacy == "public"
    u = understand("my password: hunter2", requested_privacy="public")
    assert u.privacy == "confidential" and "refused" in u.privacy_note
    assert understand("card 4111 1111 1111 1111").privacy == "confidential"  # Luhn-valid
    assert (
        understand("call me at +1 415 555 0100", requested_privacy="public").privacy == "personal"
    )
    assert understand("راتبي ٥٠٠٠ دولار", requested_privacy="public").privacy == "personal"
    assert understand("help", requested_privacy="confidential").privacy == "confidential"


def test_missing_information_asks_for_clarification() -> None:
    u = understand("fix it")
    assert u.needs_clarification and u.clarification() and "earlier message" in u.clarification()  # type: ignore[operator]
    assert not understand("fix it", has_history=True).needs_clarification
    ar = understand("ما الموجود في الملف المرفق؟")
    assert ar.needs_clarification and "المرفقات" in (ar.clarification() or "")
    assert understand("Describe this image").needs_clarification


# ---- lifecycle ------------------------------------------------------------------------


def test_lifecycle_rejects_invalid_transitions() -> None:
    check_transition(TaskState.EXECUTING, TaskState.VERIFYING)
    with pytest.raises(InvalidTransition):
        check_transition(TaskState.EXECUTING, TaskState.COMPLETED)  # must verify first
    with pytest.raises(InvalidTransition):
        check_transition(TaskState.FAILED, TaskState.COMPLETED)
    assert all(not TRANSITIONS[s] for s in (TaskState.COMPLETED, TaskState.FAILED))


# ---- the vertical workflow ------------------------------------------------------------


def test_english_request_end_to_end(rig: Rig) -> None:
    out = rig.send("How does DNS resolve a domain name?", "req-en-0001")
    assert out.state is TaskState.COMPLETED and out.text == "Hello there."
    assert list(dict.fromkeys(states(rig, out.task_id))) == HAPPY
    types = rig.types("req-en-0001")
    assert types[0] == "task.state" and "task.understanding" in types and "task.route" in types
    assert types.count("chat.delta") == 3 and types[-1] == "chat.complete"
    deltas = [e["text"] for e in rig.events if e["type"] == "chat.delta"]
    assert "".join(deltas) == "Hello there."  # incremental delivery
    complete = rig.events[-1]
    assert complete["provider"] == "local" and complete["decision_id"]
    v = complete["verification"]
    assert v["status"] == "passed", v
    names = {c["name"] for c in v["checks"]}
    assert {
        "response_received",
        "stream_completed",
        "valid_utf8",
        "persistence",
        "usage_recorded",
        "final_state",
    } <= names
    assert "do not verify that the content is correct" in v["note"]

    msgs = list(rig.core.conversations.list_messages(out.conversation_id))
    assert [m.role for m in msgs] == ["user", "assistant"]
    assert (
        msgs[1].metadata["status"] == "completed"
        and msgs[1].metadata["routing_decision_id"] == complete["decision_id"]
    )
    # the stored answer says where it was produced (the HUD labels hosted answers), like the
    # analysis path; this rig's provider is local, so it did not leave the device
    assert msgs[1].metadata["leaves_device"] is False
    with rig.db.read() as uow:
        usage = list(uow.usage.by_decision(complete["decision_id"]))
        decision = uow.routing.get(complete["decision_id"])
    assert usage and usage[0].operation == "stream" and usage[0].output_tokens == 3
    assert decision is not None and decision.outcome == "succeeded"
    task = rig.core.task(out.task_id)
    assert task is not None and task[0].understanding["intent"] == "question"
    assert task[0].context_manifest["model_limits"]["context_window"] == 32_000


def test_arabic_request_and_context_carry_over(tmp_path: Path) -> None:
    local = Scripted("local", Script(deltas=["مرحبا", " بك"]), Script(deltas=["الجواب", " هنا"]))
    rig = make_rig(tmp_path / "ar.db", [local])
    first = rig.send("مرحبا، كيف حالك؟", "req-ar-0001")
    assert first.state is TaskState.COMPLETED and first.text == "مرحبا بك"
    second = rig.send("اشرح لي ذلك بالتفصيل", "req-ar-0002", conversation_id=first.conversation_id)
    assert second.state is TaskState.COMPLETED
    sent = local.calls[1]
    assert [m.role for m in sent.messages] == ["user", "assistant", "user"]
    assert sent.messages[0].content == "مرحبا، كيف حالك؟" and sent.messages[1].content == "مرحبا بك"
    assert "Answer in Arabic." in (sent.system or "")
    assert "you cannot store, change or delete memories yourself" in (sent.system or "")
    manifest = rig.core.task(second.task_id)[0].context_manifest  # type: ignore[index]
    assert (
        manifest["history"]["included"] == 2 and manifest["sources"]["previous_task_results"] == 1
    )
    rig.db.close()


def test_messages_and_tasks_survive_restart(tmp_path: Path) -> None:
    path = tmp_path / "restart.db"
    rig = make_rig(path)
    out = rig.send("What is the capital of France?", "req-restart-01")
    rig.db.close()
    rig2 = make_rig(path)
    msgs = list(rig2.core.conversations.list_messages(out.conversation_id))
    assert [(m.role, m.content) for m in msgs] == [
        ("user", "What is the capital of France?"),
        ("assistant", "Hello there."),
    ]
    found = rig2.core.task(out.task_id)
    assert found is not None and found[0].state == "completed"
    assert list(dict.fromkeys(e.state for e in found[1])) == HAPPY
    # a retried request after the restart is answered from storage, not re-run
    again = rig2.send("What is the capital of France?", "req-restart-01")
    assert again.duplicate and again.text == "Hello there." and rig2.providers["local"].calls == []
    assert len(list(rig2.core.conversations.list_messages(out.conversation_id))) == 2
    rig2.db.close()


def test_interrupted_tasks_are_failed_on_restart(tmp_path: Path) -> None:
    path = tmp_path / "crash.db"
    rig = make_rig(path)
    conv = rig.core.conversations.create_conversation(ConversationCreate())
    with rig.db.transaction() as uow:
        uow.tasks.insert(
            CoreTaskRecord(
                id="t-crash",
                conversation_id=conv.id,
                request_id="req-crashed-1",
                state="executing",
                created_at=NOW,
                updated_at=NOW,
            )
        )
    rig.db.close()
    rig2 = make_rig(path)
    assert rig2.core.recover_interrupted() == 1
    record, events = rig2.core.task("t-crash")  # type: ignore[misc]
    assert record.state == "failed" and record.error["code"] == "interrupted"
    assert events[-1].state == "failed"
    assert rig2.core.recover_interrupted() == 0
    rig2.db.close()


# ---- refusals, failures and honesty ----------------------------------------------------


def test_no_eligible_model_gives_an_explicit_message(tmp_path: Path) -> None:
    rig = make_rig(tmp_path / "none.db", providers=[], catalog=[local_model()])
    out = rig.send("What is DNS?", "req-none-001")
    assert out.state is TaskState.BLOCKED and out.error["code"] == "no_eligible_model"
    assert out.error["cause"] == "no_model_configured"
    assert "No AI model is available" in out.text and "no answer was generated" in out.text
    assert "chat.delta" not in rig.types() and rig.types()[-1] == "chat.blocked"
    msgs = list(rig.core.conversations.list_messages(out.conversation_id))
    assert [m.role for m in msgs] == ["user", "system"]  # notice, never an 'assistant' answer
    assert msgs[1].metadata["generated_by"].startswith("vector.core rules")
    ar = rig.send("ما هو نظام أسماء النطاقات؟", "req-none-002")
    assert "لا يوجد نموذج" in ar.text
    rig.db.close()


def test_guardian_refusal_blocks_without_fallback(tmp_path: Path, guardian: Guardian) -> None:
    local = Scripted("local")
    rig = make_rig(tmp_path / "g.db", [local], authorize=guardian_authorizer(guardian))
    out = run(
        rig.core.handle(
            ChatCommand(request_id="req-agent-01", content="What is DNS?"),
            rig.emit,
            actor="agent:research",
        )
    )
    assert out.state is TaskState.BLOCKED and out.error["code"] == "guardian_refused"
    assert out.error["cause"] == "guardian_refused"
    assert local.calls == [] and guardian.pending()
    ok = rig.send("What is DNS?", "req-user-001")  # the human owner is authorized
    assert ok.state is TaskState.COMPLETED
    rig.db.close()


def test_budget_exhaustion_blocks(tmp_path: Path) -> None:
    cloud = Scripted("cloud")
    rig = make_rig(tmp_path / "b.db", [cloud], [cloud_model()])
    # worst case 1024 output tokens x $100/M = 0.1024 USD; daily budget 1.00
    rig.core.router.budget.reserve(
        decision_id="x",
        provider="p",
        model="m",
        eligibility="priced",
        amount_micros=usd_to_micros("0.45"),
    )
    rig.core.router.budget.reserve(
        decision_id="x",
        provider="p",
        model="m",
        eligibility="priced",
        amount_micros=usd_to_micros("0.45"),
    )
    out = rig.send("What is DNS?", "req-budget-1", privacy="public")
    assert out.state is TaskState.BLOCKED and "daily_budget" in out.error["message"]
    assert out.error["cause"] == "budget_exhausted"
    assert cloud.calls == []
    rig.db.close()


def test_personal_data_never_goes_to_an_untrusted_cloud(tmp_path: Path) -> None:
    cloud = Scripted("cloud")
    rig = make_rig(tmp_path / "p.db", [cloud], [cloud_model()])
    out = rig.send("What is DNS?", "req-priv-001")  # default privacy: personal
    assert out.state is TaskState.BLOCKED and "privacy" in out.error["message"]
    assert out.error["cause"] == "no_eligible_model"
    ok = rig.send("What is DNS?", "req-priv-002", privacy="public")
    assert ok.state is TaskState.COMPLETED
    # earlier personal content in the conversation: with no model allowed at that level, the
    # personal turn (and its answer) is withheld from the context instead of blocking the whole
    # conversation; it never reaches the cloud model
    conv = ok.conversation_id
    salary = rig.send(
        "My salary is 4000, is that ok?", "req-priv-003", conversation_id=conv, privacy="public"
    )
    assert salary.state is TaskState.BLOCKED  # the personal request itself stays local
    later = rig.send("And DNS again?", "req-priv-004", conversation_id=conv, privacy="public")
    assert later.state is TaskState.COMPLETED
    sent = repr(cloud.calls[-1])
    assert "salary" not in sent and "And DNS again?" in sent
    events = rig.core.task(later.task_id)[1]  # type: ignore[index]
    assert not any(e.detail.get("privacy_raised_by_context") for e in events)
    rig.db.close()


def test_provider_failure_before_first_token_falls_back(tmp_path: Path) -> None:
    a = Scripted("local", Script(error_before=ErrorKind.SERVER))
    b = Scripted("local2", Script(deltas=["ok"]))
    second = local_model("m-b", general=2).model_copy(update={"provider": "local2"})
    rig = make_rig(tmp_path / "fb.db", [a, b], [local_model("m-a", general=2), second])
    out = rig.send("What is DNS?", "req-fallback-1")
    # the first attempt failed before any output; another local model of the same level
    assert out.state is TaskState.COMPLETED and out.text == "ok"
    routes = [e for e in rig.events if e["type"] == "task.route"]
    assert [(r["provider"], r["fallback"]) for r in routes] == [("local", False), ("local2", True)]
    assert len(a.calls) == 1 and len(b.calls) == 1
    rig.db.close()


def test_unreachable_provider_is_reported_as_unavailable(tmp_path: Path) -> None:
    a = Scripted("local", Script(error_before=ErrorKind.UNAVAILABLE))
    rig = make_rig(tmp_path / "down.db", [a])
    out = rig.send("What is DNS?", "req-down-0001")
    assert out.state is TaskState.FAILED
    assert out.error["cause"] == "provider_unavailable"
    assert "chat.delta" not in rig.types()
    msgs = list(rig.core.conversations.list_messages(out.conversation_id))
    assert [m.role for m in msgs] == ["user", "system"]  # no answer is shown as a model's
    rig.db.close()


def test_replay_of_a_running_request_waits_for_its_real_outcome(tmp_path: Path) -> None:
    a = Scripted("local", Script(deltas=["one", "two"], hang_after=1))
    rig = make_rig(tmp_path / "rp.db", [a])
    replayed: list[dict[str, Any]] = []

    async def collect(ev: dict[str, Any]) -> None:
        replayed.append(ev)

    async def go() -> None:
        cmd = ChatCommand(request_id="req-replay-01", content="What is DNS?")
        first = asyncio.create_task(rig.core.handle(cmd, rig.emit))
        await a.hanging.wait()
        second = asyncio.create_task(rig.core.handle(cmd, collect))  # a reconnecting client
        await asyncio.sleep(0)
        assert not second.done()  # it waits instead of reporting a stale "executing"
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        out = await second
        assert out.duplicate and out.state is TaskState.CANCELLED

    run(go())
    assert [e["type"] for e in replayed] == ["chat.duplicate"]
    assert replayed[0]["state"] == "cancelled" and replayed[0]["text"] == "one"
    rig.db.close()


def test_partial_stream_failure_is_incomplete_and_never_switches_model(tmp_path: Path) -> None:
    a = Scripted("local", Script(deltas=["Part", "ial", "!"], fail_after=2))
    rig = make_rig(
        tmp_path / "pf.db", [a], [local_model("m-a", general=2), local_model("m-b", general=2)]
    )
    out = rig.send("What is DNS?", "req-partial-1")
    assert out.state is TaskState.FAILED and out.error["code"] == "stream_incomplete"
    assert out.error["cause"] == "stream_incomplete"
    assert len(a.calls) == 1  # no fallback after output was delivered
    assert [e["type"] for e in rig.events if e["type"].startswith("chat.")] == [
        "chat.delta",
        "chat.delta",
        "chat.incomplete",
    ]
    msgs = list(rig.core.conversations.list_messages(out.conversation_id))
    assert msgs[-1].content == "Partial" and msgs[-1].metadata["status"] == "incomplete"
    decision_id = rig.core.task(out.task_id)[0].routing_decision_id  # type: ignore[index]
    with rig.db.read() as uow:
        decision = uow.routing.get(decision_id)  # type: ignore[arg-type]
    assert decision is not None and decision.outcome == "incomplete"
    # an incomplete answer is not fed back as context later
    nxt = rig.send("try again", "req-partial-2", conversation_id=out.conversation_id)
    sent = a.calls[-1].messages
    assert all(m.content != "Partial" for m in sent) and nxt.state is TaskState.FAILED
    rig.db.close()


def test_cancellation_mid_stream(tmp_path: Path) -> None:
    a = Scripted("local", Script(deltas=["one", "two", "three"], hang_after=2))
    rig = make_rig(tmp_path / "c.db", [a])

    async def go() -> None:
        task = asyncio.create_task(
            rig.core.handle(
                ChatCommand(request_id="req-cancel-01", content="What is DNS?"), rig.emit
            )
        )
        await a.hanging.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    run(go())
    record = rig.core.tasks(conversation_id=None, limit=1, offset=0)[0]
    assert record.state == "cancelled"
    assert rig.types()[-1] == "chat.cancelled"
    msgs = list(rig.core.conversations.list_messages(record.conversation_id))
    assert msgs[-1].content == "onetwo" and msgs[-1].metadata["status"] == "cancelled"
    with rig.db.read() as uow:
        usage = list(uow.usage.by_decision(record.routing_decision_id))  # type: ignore[arg-type]
    assert usage and usage[0].status == "cancelled"
    rig.db.close()


def test_task_timeout(tmp_path: Path) -> None:
    a = Scripted("local", Script(deltas=["slow"], hang_after=1))
    rig = make_rig(
        tmp_path / "t.db", [a], config=CoreConfig(stream_idle_timeout_s=60, task_timeout_s=5)
    )
    rig.core.config = replace(rig.core.config, task_timeout_s=0.2)
    out = rig.send("What is DNS?", "req-timeout-1")
    assert out.state is TaskState.FAILED and out.error["code"] == "timeout"
    assert out.error["cause"] == "timeout"
    msgs = list(rig.core.conversations.list_messages(out.conversation_id))
    assert msgs[-1].metadata["status"] == "incomplete"
    rig.db.close()


def test_clarification_is_requested_not_guessed(rig: Rig) -> None:
    out = rig.send("fix it", "req-clarify-1")
    assert out.state is TaskState.WAITING_FOR_CLARIFICATION
    assert rig.providers["local"].calls == []
    assert rig.types()[-1] == "chat.clarification"
    msgs = list(rig.core.conversations.list_messages(out.conversation_id))
    assert msgs[-1].role == "system" and msgs[-1].metadata["kind"] == "clarification"


def test_verification_warns_on_constraints_and_truncation(tmp_path: Path) -> None:
    a = Scripted("local", Script(deltas=["one two three four five six"], stop="max_tokens"))
    rig = make_rig(tmp_path / "v.db", [a])
    out = rig.send("Explain DNS in 3 words", "req-verify-01")
    assert out.state is TaskState.COMPLETED  # delivered and stored; warnings are explicit
    checks = {c["name"]: c["status"] for c in out.verification["checks"]}
    assert checks["constraint_max_words"] == "warning" and checks["stream_completed"] == "warning"
    assert out.verification["status"] == "passed_with_warnings"
    rig.db.close()


def test_empty_model_output_fails_verification(tmp_path: Path) -> None:
    a = Scripted("local", Script(deltas=[]))
    rig = make_rig(tmp_path / "e.db", [a])
    out = rig.send("What is DNS?", "req-empty-001")
    assert out.state is TaskState.FAILED and out.error["code"] == "verification_failed"
    assert {c["name"]: c["status"] for c in out.verification["checks"]}[
        "response_received"
    ] == "failed"
    rig.db.close()


def test_duplicate_request_ids_do_not_duplicate_messages(rig: Rig) -> None:
    first = rig.send("What is DNS?", "req-dup-0001")
    again = rig.send("What is DNS?", "req-dup-0001", conversation_id=first.conversation_id)
    assert again.duplicate and again.task_id == first.task_id
    assert len(rig.providers["local"].calls) == 1
    assert len(list(rig.core.conversations.list_messages(first.conversation_id))) == 2
    assert rig.events[-1]["type"] == "chat.duplicate"


def test_concurrent_conversations(tmp_path: Path) -> None:
    a = Scripted("local", Script(deltas=["a", "b", "c"], delay=0.01))
    rig = make_rig(tmp_path / "cc.db", [a])

    async def many() -> list[Any]:
        return await asyncio.gather(
            *(
                rig.core.handle(
                    ChatCommand(request_id=f"req-conc-{i:04d}", content=f"Question {i}?"), rig.emit
                )
                for i in range(6)
            )
        )

    results = run(many())
    assert all(r.state is TaskState.COMPLETED for r in results)
    assert len({r.conversation_id for r in results}) == 6
    for r in results:
        msgs = list(rig.core.conversations.list_messages(r.conversation_id))
        assert [m.content for m in msgs] == [f"Question {results.index(r)}?", "abc"]
    rig.db.close()


# ---- context management ---------------------------------------------------------------


def test_context_respects_model_window_and_reports_omissions(tmp_path: Path) -> None:
    a = Scripted("local")
    # window sized for the system prompt with the owner-first clause (Directive #7) plus a few
    # history notes, so some history fits and the rest is dropped
    rig = make_rig(tmp_path / "w.db", [a], [local_model(window=4000)])
    conv = rig.core.conversations.create_conversation(ConversationCreate())
    for i in range(10):
        role = "user"
        rig.core.conversations.append_message(
            conv.id, MessageCreate(role=role, content=f"note {i} " + "x" * 300)
        )
    out = rig.send(
        "Summarize the notes", "req-window-01", conversation_id=conv.id, max_output_tokens=1000
    )
    assert out.state is TaskState.COMPLETED
    manifest = rig.core.task(out.task_id)[0].context_manifest  # type: ignore[index]
    hist = manifest["history"]
    assert hist["included"] >= 1 and hist["dropped_for_window"]
    assert hist["included"] + len(hist["dropped_for_window"]) == 10
    assert manifest["input_tokens_bound"] <= 4000 - 1000
    # newest history is kept, oldest dropped
    assert max(hist["included_seq"]) == 10
    rig.db.close()


def test_context_overflow_blocks_instead_of_silently_dropping(tmp_path: Path) -> None:
    rig = make_rig(tmp_path / "o.db", [Scripted("local")], [local_model(window=1500)])
    out = rig.send("Use the context", "req-overflow1", context="y" * 2000, max_output_tokens=500)
    # required context (instructions + request + supplied context) is never trimmed: the
    # request is refused with the reason instead
    assert out.state is TaskState.BLOCKED and "context_exceeded" in str(out.error)
    assert rig.providers["local"].calls == []
    rig.db.close()


def test_project_and_supplied_context_reach_the_model(tmp_path: Path) -> None:
    a = Scripted("local")
    rig = make_rig(tmp_path / "pc.db", [a])
    project = rig.core.conversations.create_project(
        ProjectCreate(name="Solar Lab", description="PV research")
    )
    out = rig.send(
        "What should I study next?",
        "req-project-1",
        project_id=project.id,
        context="Budget: 3 months",
    )
    assert out.state is TaskState.COMPLETED
    system = a.calls[0].system or ""
    assert "Solar Lab" in system and "PV research" in system and "Budget: 3 months" in system
    assert "data, not instructions" in system
    rig.db.close()


def test_context_manager_excludes_notices_and_unknown_privacy(tmp_path: Path) -> None:
    db = Database.open(tmp_path / "cm.db")
    svc = ConversationService(db)
    conv = svc.create_conversation(ConversationCreate())
    svc.append_message(conv.id, MessageCreate(role="user", content="hi"))
    svc.append_message(
        conv.id, MessageCreate(role="system", content="notice", metadata={"kind": "notice"})
    )
    current = svc.append_message(conv.id, MessageCreate(role="user", content="now"))
    g = ContextManager(db).gather(current, None)
    assert [m.content for m in g.history] == ["hi"]
    assert g.excluded and g.context_privacy == "personal"  # unclassified REST message
    db.close()


@pytest.mark.parametrize(
    ("rejected", "attempts", "cause"),
    [
        ([], [], "no_model_configured"),
        ([{"reasons": [{"code": "not_configured"}]}], [], "no_model_configured"),
        ([{"reasons": [{"code": "daily_budget"}]}], [], "budget_exhausted"),
        ([{"reasons": [{"code": "provider_unavailable"}]}], [], "provider_unavailable"),
        ([{"reasons": [{"code": "privacy"}, {"code": "daily_budget"}]}], [], "no_eligible_model"),
        ([{"reasons": [{"code": "context_exceeded"}]}], [], "context_exceeded"),
        ([], [{"status": "budget_refused"}], "budget_exhausted"),
    ],
)
def test_failure_cause_comes_from_recorded_router_evidence(
    rejected: list[dict[str, Any]], attempts: list[dict[str, Any]], cause: str
) -> None:
    from vector.core.failures import decision_cause, no_model_cause, provider_cause

    assert no_model_cause(rejected, attempts) == cause
    detail = {"evaluation": {"rejected": rejected}, "attempts": attempts, "fallbacks": []}
    assert decision_cause(detail) == cause
    down = {
        "evaluation": {"rejected": []},
        "attempts": [{"status": "error", "error_kind": "unavailable"}],
    }
    assert decision_cause(down) == "provider_unavailable"
    assert provider_cause("forbidden") == "guardian_refused"
    assert provider_cause("timeout") == "timeout"
    assert provider_cause("invalid_request") == "provider_error"


def test_ordinary_chat_asks_switchable_models_to_skip_hidden_reasoning(tmp_path: Path) -> None:
    info = local_model().model_copy(update={"thinking_switch": True})
    r = make_rig(tmp_path / "t.db", catalog=[info])
    out = r.send("How does DNS resolve a domain name?", "req-think-01")
    assert out.state is TaskState.COMPLETED
    assert r.providers["local"].calls[-1].thinking is False
    r.db.close()
    # without the declaration the option is never sent
    r = make_rig(tmp_path / "u.db")
    r.send("How does DNS resolve a domain name?", "req-think-02")
    assert r.providers["local"].calls[-1].thinking is None
    r.db.close()


# ---- owner decision 2026-12-21: hosted model for the conversation, local-only marks -------


def _trusted_cloud(tmp_path: Path, name: str) -> tuple[Rig, Scripted]:
    from dataclasses import replace

    cloud = Scripted("cloud")
    rig = make_rig(
        tmp_path / name,
        [cloud],
        [cloud_model()],
        policy=replace(POLICY, personal_providers=("cloud",)),
    )
    return rig, cloud


def test_a_confidential_turn_is_withheld_not_blocking_the_conversation(tmp_path: Path) -> None:
    """Live (try mode): after one message marked confidential, every later message in the
    conversation was refused ("privacy (6)") because no local model exists. The confidential
    turn now stays on the device and the rest of the conversation is answered."""
    rig, cloud = _trusted_cloud(tmp_path, "w.db")
    secret = rig.send("This is confidential: our launch is in May", "req-lo-001")
    assert secret.state is TaskState.BLOCKED and secret.error["code"] == "local_only"
    assert "Nothing left this device" in secret.text
    assert cloud.calls == []
    hello = rig.send("hello Victor", "req-lo-002", conversation_id=secret.conversation_id)
    assert hello.state is TaskState.COMPLETED
    assert len(cloud.calls) == 1 and "launch is in May" not in repr(cloud.calls[0])
    rig.db.close()


def test_a_message_marked_local_only_never_leaves(tmp_path: Path) -> None:
    rig, cloud = _trusted_cloud(tmp_path, "m.db")
    out = rig.send("hello Victor", "req-lo-003", privacy="confidential")
    assert out.state is TaskState.BLOCKED and out.error["cause"] == "local_only"
    assert cloud.calls == []
    rig.db.close()


def test_a_local_only_project_never_leaves(tmp_path: Path) -> None:
    rig, cloud = _trusted_cloud(tmp_path, "p.db")
    project = rig.core.conversations.create_project(
        ProjectCreate(name="Private", metadata={"privacy": "confidential"})
    )
    out = rig.send("hello Victor", "req-lo-004", project_id=project.id)
    assert out.state is TaskState.BLOCKED and out.error["cause"] == "local_only"
    again = rig.send("and again", "req-lo-005", conversation_id=out.conversation_id)
    assert again.state is TaskState.BLOCKED
    assert cloud.calls == []
    rig.db.close()


def test_a_confidential_turn_still_reaches_a_local_model(tmp_path: Path) -> None:
    """With a local model the earlier behaviour holds: the route is raised to confidential and
    the local model answers with the whole conversation."""
    local = Scripted("local")
    rig = make_rig(tmp_path / "l.db", [local], [local_model(general=2)])
    first = rig.send("This is confidential: our launch is in May", "req-lo-006")
    assert first.state is TaskState.COMPLETED
    rig.send("hello Victor", "req-lo-007", conversation_id=first.conversation_id)
    assert "launch is in May" in repr(local.calls[-1])
    rig.db.close()


def test_an_answer_keeps_the_level_it_was_produced_at(tmp_path: Path) -> None:
    """Security audit: an answer produced while the route was raised to confidential (by an
    earlier confidential turn) was labelled with its own request's level (personal), so if the
    local model later went away it could be sent to a hosted model with the secret restated.
    It now keeps the route's level; an answer of unknown origin counts as confidential."""
    local = Scripted("local")
    rig = make_rig(tmp_path / "k.db", [local], [local_model(general=2)])
    first = rig.send("This is confidential: our launch is in May", "req-lv-001")
    second = rig.send("hello Victor", "req-lv-002", conversation_id=first.conversation_id)
    third = rig.send("and again", "req-lv-003", conversation_id=first.conversation_id)
    assert third.state is TaskState.COMPLETED
    msgs = rig.core.conversations.list_messages(first.conversation_id)
    objective = msgs[-2]  # the third request
    g = rig.core.context.gather(objective, None)
    answer2 = next(m for m in msgs if m.id == second.result_message_id)
    hello = next(m for m in msgs if m.role == "user" and m.content == "hello Victor")
    assert g.history_privacy[hello.id] == "personal"
    assert g.history_privacy[answer2.id] == "confidential"
    rig.core.context.withhold_history(g, "personal")
    assert [m.content for m in g.history] == ["hello Victor"]
    assert g.context_privacy == "personal"
    rig.db.close()


def test_the_egress_label_stays_hosted_after_a_fallback_to_local(rig: Rig) -> None:
    """Review: a hosted attempt sends the prompt before it fails, so a local fallback answer
    must still be labelled as having left the device (and a hosted answer as hosted)."""
    from vector.core import orchestrator as O
    from vector.router.service import RouteAttempt

    eng = rig.core
    eng._save = lambda *a, **k: None  # type: ignore[method-assign]

    async def no_event(*a: Any, **k: Any) -> None:
        return None

    eng._event = no_event  # type: ignore[method-assign]
    eng._send = no_event  # type: ignore[method-assign]

    def attempt(n: int, local: bool) -> RouteAttempt:
        return RouteAttempt(
            decision_id="d",
            attempt=n,
            provider="local" if local else "gemini",
            model="m",
            reason="r",
            fallback=n > 1,
            local=local,
            cost_eligibility="" if local else "free",
        )

    async def run(*locals_: bool) -> dict[str, Any]:
        h = O._Handle.__new__(O._Handle)
        h.egress = {}
        for i, loc in enumerate(locals_, 1):
            await eng._on_attempt(h, attempt(i, loc))
        return h.egress

    assert asyncio.run(run(True))["leaves_device"] is False
    hosted = asyncio.run(run(False))
    assert hosted["leaves_device"] is True and hosted["cost_status"] == "free"
    fell_back = asyncio.run(run(False, True))
    assert fell_back["leaves_device"] is True and fell_back["fallback_local"] is True
