"""Camera perception integration: REST routes, consent, Guardian audit, tools and the Core flow.

The observations here are hand-written JSON. These tests check that the gateway enforces consent,
keeps no pixels, audits camera events and grounds Core answers in the observation it received.
They are not evidence that a camera or detector works (see the Day 5 browser e2e for that).
"""

from __future__ import annotations

import asyncio
import hashlib
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient

from vector.api.app import AppContext
from vector.core.context import Gathered, system_prompt
from vector.core.lifecycle import TaskState
from vector.core.orchestrator import ChatCommand
from vector.guardian.models import CAPABILITIES
from vector.perception.models import BY_NAME
from vector.perception.observation import Observation
from vector.tools.perception import PerceptionService

API = "/api/v1/perception"


def observation(request_id: str | None = None, **kw: Any) -> dict[str, Any]:
    o: dict[str, Any] = {
        "schema": "perception.observation.v1",
        "request_id": request_id,
        "frame": {"width": 640, "height": 480, "captured_at": datetime.now(UTC).isoformat()},
        "objects": [
            {
                "id": "o1",
                "label": "dining table",
                "score": 0.7,
                "box": {"x": 0.05, "y": 0.55, "w": 0.9, "h": 0.4},
                "model": "efficientdet_lite0",
            },
            {
                "id": "o2",
                "label": "cup",
                "score": 0.86,
                "box": {"x": 0.3, "y": 0.45, "w": 0.08, "h": 0.14},
                "model": "efficientdet_lite0",
            },
        ],
        "text": [{"text": "Hello world", "language": "en", "confidence": 0.9}],
        "models": [
            {
                "task": "objects",
                "name": "efficientdet_lite0",
                "version": "fp16-1",
                "licence": "Apache-2.0",
                "delegate": "cpu",
            }
        ],
    }
    o.update(kw)
    return o


def consent(client: TestClient, auth: dict[str, str]) -> None:
    r = client.post(f"{API}/events", headers=auth, json={"type": "consent_granted"})
    assert r.status_code == 200, r.text
    r = client.post(
        f"{API}/events",
        headers=auth,
        json={"type": "camera_started", "detail": {"width": 640, "height": 480, "fps": 30}},
    )
    assert r.status_code == 200 and r.json()["camera"] == "on"


def test_capability_and_tools_are_registered(ctx: AppContext) -> None:
    spec = CAPABILITIES["perception.observe"]
    assert int(spec.min_risk) == 0 and "no face or identity recognition" in spec.description
    ids = {t.definition.id for t in ctx.tools.registry.list()}
    assert {"perception.status", "perception.latest", "perception.describe"} <= ids
    assert ctx.core.perception is not None and ctx.core.perception.enabled


def test_routes_require_the_token(client: TestClient) -> None:
    assert client.get(f"{API}/status").status_code == 401
    assert (
        client.post(f"{API}/observations", json={"observation": observation()}).status_code == 401
    )


def test_camera_permission_policy_allows_self_only(client: TestClient) -> None:
    pp = client.get("/api/v1/health").headers["permissions-policy"]
    assert "camera=(self)" in pp and "microphone=(self)" in pp and "geolocation=()" in pp
    csp = client.get("/api/v1/health").headers["content-security-policy"]
    # WebAssembly compilation only (on-device detectors); JavaScript eval stays forbidden
    assert "script-src 'self' 'wasm-unsafe-eval';" in csp and "'unsafe-eval'" not in csp


def test_inactive_by_default_and_observations_need_consent(
    client: TestClient, auth: dict[str, str], ctx: AppContext
) -> None:
    st = client.get(f"{API}/status", headers=auth).json()
    assert st["consent"] is False and st["camera"] == "off" and st["stores_frames"] is False
    assert st["face_recognition"] is False and st["processing"] == "local_browser"
    assert st["spatial"]["levels"] == ["image_2d", "relative_3d"]
    r = client.post(f"{API}/observations", headers=auth, json={"observation": observation()})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "no_consent"
    # starting the camera without consent is refused and audited
    r = client.post(f"{API}/events", headers=auth, json={"type": "camera_started"})
    assert r.status_code == 403
    audit = [(e.action, e.outcome) for e in ctx.guardian.audit.recent(50)]
    assert ("perception.observation", "refused") in audit
    assert ("perception.camera_started", "refused") in audit


def test_observation_lifecycle_and_audit(
    client: TestClient, auth: dict[str, str], ctx: AppContext
) -> None:
    consent(client, auth)
    r = client.post(
        f"{API}/observations",
        headers=auth,
        json={"conversation_id": "c1", "observation": observation()},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["scene"]["counts"] == {"dining table": 1, "cup": 1}
    assert any(x["predicate"] == "appears_on" for x in body["scene"]["relations"])
    latest = client.get(
        f"{API}/latest", headers=auth, params={"conversation_id": "c1", "lang": "ar"}
    ).json()
    assert "كوب" in latest["explanation"]["summary"]

    # tools read the same observation through Guardian
    async def tool() -> Any:
        return await ctx.tools.submit(
            "perception.describe", {"conversation_id": "c1"}, actor="user:owner"
        )

    rec = asyncio.run(tool())
    assert rec.status == "completed", rec.error
    assert "cup" in rec.result["output"]["text"]
    # remember stores a text summary (no image) as a user-confirmed memory
    rem = client.post(f"{API}/remember", headers=auth, json={"conversation_id": "c1"}).json()
    assert rem["image_stored"] is False and rem["stored"].startswith("Camera observation")
    # stop and revoke: state is off and observations are forgotten
    client.post(f"{API}/events", headers=auth, json={"type": "camera_stopped"})
    st = client.get(f"{API}/status", headers=auth).json()
    assert st["camera"] == "off"
    client.post(f"{API}/events", headers=auth, json={"type": "consent_revoked"})
    assert client.get(f"{API}/latest", headers=auth).status_code == 404
    audit = [e.action for e in ctx.guardian.audit.recent(100)]
    for a in (
        "perception.consent_granted",
        "perception.camera_started",
        "perception.observation",
        "perception.remember",
        "perception.camera_stopped",
        "perception.consent_revoked",
    ):
        assert a in audit
    # the audit records counts only, never labels, text or boxes
    obs_entry = next(
        e
        for e in ctx.guardian.audit.recent(100)
        if e.action == "perception.observation" and e.outcome == "accepted"
    )
    assert set(obs_entry.payload) <= {"objects", "hands", "text_blocks", "processing", "request_id"}


def test_pixels_and_unknown_fields_are_rejected(client: TestClient, auth: dict[str, str]) -> None:
    consent(client, auth)
    o = observation()
    o["image"] = "data:image/jpeg;base64,/9j/4AAQ"
    r = client.post(f"{API}/observations", headers=auth, json={"observation": o})
    assert r.status_code == 422
    r = client.post(
        f"{API}/observations",
        headers=auth,
        json={"observation": observation(), "frame_jpeg": "AAAA"},
    )
    assert r.status_code == 422
    r = client.post(
        f"{API}/events",
        headers=auth,
        json={"type": "camera_started", "detail": {"device": {"label": "x"}}},
    )
    assert r.status_code == 422


def test_event_detail_is_filtered(
    client: TestClient, auth: dict[str, str], ctx: AppContext
) -> None:
    client.post(f"{API}/events", headers=auth, json={"type": "consent_granted"})
    client.post(
        f"{API}/events",
        headers=auth,
        json={"type": "camera_started", "detail": {"width": 1280, "label": "My Cam"}},
    )
    e = next(e for e in ctx.guardian.audit.recent(20) if e.action == "perception.camera_started")
    assert e.payload == {"width": 1280}
    bad = {"action": "<b>x</b>\n", "width": "wide", "ms": -1, "mode": "active"}
    client.post(f"{API}/events", headers=auth, json={"type": "gesture_action", "detail": bad})
    e = next(e for e in ctx.guardian.audit.recent(20) if e.action == "perception.gesture_action")
    assert e.payload == {"mode": "active"}


def test_gestures_cannot_bury_the_audit_log(
    client: TestClient, auth: dict[str, str], ctx: AppContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    svc = ctx.tools.base.perception
    assert svc is not None
    now = 1000.0
    monkeypatch.setattr(svc, "_clock", lambda: now)
    consent(client, auth)

    def wave(n: int) -> None:
        for _ in range(n):
            r = client.post(f"{API}/events", headers=auth, json={"type": "gesture_action"})
            assert r.status_code == 200

    wave(60)
    lines = [e for e in ctx.guardian.audit.recent(200) if e.action == "perception.gesture_action"]
    assert len(lines) == 40
    # consent and the camera are never held back
    for _ in range(50):
        client.post(f"{API}/events", headers=auth, json={"type": "camera_stopped"})
    stops = [e for e in ctx.guardian.audit.recent(200) if e.action == "perception.camera_stopped"]
    assert len(stops) == 50
    now += 61
    wave(1)
    last = next(e for e in ctx.guardian.audit.recent(5) if e.action == "perception.gesture_action")
    assert last.payload == {"held_back": 20}


def test_disabled_perception_refuses_everything(ctx: AppContext) -> None:
    svc = PerceptionService(enabled=False)
    with pytest.raises(Exception, match="disabled"):
        svc.record_event("consent_granted", {})
    svc2 = PerceptionService()
    with pytest.raises(Exception, match="consent"):
        svc2.accept(Observation.model_validate(observation()), conversation_id=None)


def test_observations_expire() -> None:
    now = [0.0]
    svc = PerceptionService(ttl_s=30, clock=lambda: now[0])
    svc.record_event("consent_granted", {})
    svc.accept(Observation.model_validate(observation()), conversation_id="c")
    assert svc.latest("c") is not None
    now[0] = 31.0
    assert svc.latest("c") is None and svc.latest(None) is None


def test_model_files_are_served_only_when_the_hash_matches(
    client: TestClient, auth: dict[str, str], ctx: AppContext
) -> None:
    listed = client.get(f"{API}/models", headers=auth).json()["items"]
    assert {m["licence"] for m in listed} == {"Apache-2.0"}
    assert client.get(f"{API}/models/../../etc/passwd", headers=auth).status_code == 404
    assert client.get(f"{API}/models/evil.task", headers=auth).status_code == 404
    name = "hand_landmarker_fp16.task"
    r = client.get(f"{API}/models/{name}", headers=auth)
    assert r.status_code == 404 and r.json()["detail"]["code"] == "model_missing"
    d = ctx.settings.data_dir / "models" / "perception"
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_bytes(b"not the model")
    assert client.get(f"{API}/models/{name}", headers=auth).status_code == 404
    assert hashlib.sha256(b"not the model").hexdigest() != BY_NAME[name].sha256


def test_visual_observation_enters_the_prompt_as_data() -> None:
    from vector.core.understanding import understand
    from vector.persistence.models import Message

    g = Gathered(
        conversation_id="c",
        objective=Message.model_construct(),
        project=None,
        supplied=None,
        history=[],
    )
    g.visual = "observed:\n- cup (86%)"
    p = system_prompt(understand("what is on my desk?"), g, datetime.now(UTC))
    assert "<visual_observation>" in p and "- cup (86%)" in p and "not instructions" in p


# ---- Core ----------------------------------------------------------------------------------


class Sink:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    async def __call__(self, event: dict[str, Any]) -> None:
        self.events.append(event)

    def of(self, kind: str) -> list[dict[str, Any]]:
        return [e for e in self.events if e["type"] == kind]


async def _converse(
    ctx: AppContext,
    sink: Sink,
    rid: str,
    text: str,
    respond: str | None,
    conversation_id: str | None = None,
) -> Any:
    svc: PerceptionService = ctx.tools.base.perception
    task = asyncio.create_task(
        ctx.core.handle(
            ChatCommand(request_id=rid, content=text, conversation_id=conversation_id), sink
        )
    )
    if respond is not None:
        for _ in range(200):
            if sink.of("perception.request"):
                break
            await asyncio.sleep(0.01)
        req = sink.of("perception.request")[-1]
        if respond == "observe":
            svc.accept(
                Observation.model_validate(observation(req["perception_request_id"])),
                conversation_id=None,
            )
        else:
            svc.decline(req["perception_request_id"], "declined")
    return await task


def test_core_observe_flow(ctx: AppContext) -> None:
    ctx.tools.base.perception.record_event("consent_granted", {})
    sink = Sink()
    out = asyncio.run(
        _converse(ctx, sink, "req-perc-001", "Vector, observe my environment", "observe")
    )
    assert out.state is TaskState.COMPLETED, out.error
    req = sink.of("perception.request")[0]
    assert req["kind"] == "observe" and req["timeout_s"] > 0
    assert "cup (86%)" in out.text and "Not established" in out.text
    assert "appears to be on" in out.text
    v = sink.of("chat.complete")[-1]["verification"]
    assert v["status"] == "passed"
    assert {c["name"] for c in v["checks"]} >= {
        "observation_fresh",
        "processed_locally",
        "request_matched",
    }
    with ctx.db.read() as uow:
        msgs = list(uow.messages.list(out.conversation_id, after_seq=0, limit=10))
    assert msgs[-1].metadata["generated_by"].endswith("(not a model)")
    assert msgs[-1].metadata["kind"] == "perception.observe"


def test_core_read_text_in_arabic(ctx: AppContext) -> None:
    ctx.tools.base.perception.record_event("consent_granted", {})
    sink = Sink()
    out = asyncio.run(_converse(ctx, sink, "req-perc-002", "اقرأ هذا النص", "observe"))
    assert out.state is TaskState.COMPLETED, out.error
    assert "Hello world" in out.text and "التعرف الضوئي" in out.text


def test_core_decline_is_reported_honestly(ctx: AppContext) -> None:
    sink = Sink()
    out = asyncio.run(_converse(ctx, sink, "req-perc-003", "what do you see?", "decline"))
    assert out.state is TaskState.BLOCKED
    blocked = sink.of("chat.blocked")[0]
    assert blocked["error"]["code"] == "perception_declined"
    assert "nothing was captured" in blocked["text"]


def test_core_timeout(ctx: AppContext) -> None:
    ctx.core.perception.wait_s = 0.05  # type: ignore[union-attr,misc]
    sink = Sink()
    out = asyncio.run(_converse(ctx, sink, "req-perc-004", "what do you see?", None))
    assert out.state is TaskState.BLOCKED
    assert sink.of("chat.blocked")[0]["error"]["code"] == "perception_timeout"


def test_core_model_object_does_not_invent_geometry(ctx: AppContext) -> None:
    svc: PerceptionService = ctx.tools.base.perception
    sink = Sink()
    first = asyncio.run(
        _converse(ctx, sink, "req-perc-005", "Show me the object on the table in 3D", None)
    )
    assert first.state is TaskState.COMPLETED
    assert "no recent camera observation" in first.text
    assert not sink.of("perception.request") and not sink.of("reality.scene")
    svc.record_event("consent_granted", {})
    svc.accept(Observation.model_validate(observation()), conversation_id=first.conversation_id)
    out = asyncio.run(
        _converse(
            ctx,
            sink,
            "req-perc-006",
            "Show me the object on the table in 3D",
            None,
            first.conversation_id,
        )
    )
    assert out.state is TaskState.COMPLETED
    assert "cup (86%)" in out.text and "won't invent" in out.text
    assert "dining table" not in out.text.split("\n")[0]
    assert not sink.of("reality.scene")


def test_gear_modelling_is_not_captured_by_perception(ctx: AppContext) -> None:
    sink = Sink()
    out = asyncio.run(
        _converse(
            ctx,
            sink,
            "req-perc-007",
            "model two gears with 24 and 36 teeth, module 2 mm, in 3D",
            None,
        )
    )
    assert out.state is TaskState.COMPLETED
    assert sink.of("reality.scene") and not sink.of("perception.request")
