"""Reality Engine integration: REST routes, tool service + Guardian, and the Core flow.

The Core tests use the deterministic modelling path (no model is selected or called): they are
evidence that a structured request reaches the engine through Guardian, not of a real-model
conversation.
"""

from __future__ import annotations

import asyncio
import base64
import struct
from typing import Any

from fastapi.testclient import TestClient

from vector.api.app import AppContext
from vector.core.lifecycle import TaskState
from vector.core.orchestrator import ChatCommand
from vector.guardian.models import CAPABILITIES

API = "/api/v1/reality"
DIRECTIVE = (
    "Create a mechanical assembly with two interlocking gears. Make the primary gear have 24 "
    "teeth and the secondary gear have 36 teeth."
)
REQ = {"teeth": [24, 36], "module_mm": 2}


def _create(client: TestClient, auth: dict[str, str], req: dict[str, Any] = REQ) -> Any:
    return client.post(f"{API}/scenes", headers=auth, json={"request": req})


def test_capability_is_registered_at_r0() -> None:
    spec = CAPABILITIES["reality.modeling"]
    assert int(spec.min_risk) == 0
    assert "no code" in spec.description


def test_routes_require_the_token(client: TestClient) -> None:
    assert client.get(f"{API}/capabilities").status_code == 401
    assert client.post(f"{API}/scenes", json={"request": REQ}).status_code == 401


def test_capabilities_list_the_honest_solver_catalogue(
    client: TestClient, auth: dict[str, str]
) -> None:
    caps = client.get(f"{API}/capabilities", headers=auth).json()
    status = {s["id"]: s["status"] for s in caps["solvers"]}
    assert status["kinematics.gear_train"] == "implemented"
    assert status["structural.fea"] == "not_implemented"
    assert caps["critical_inputs"] == ["teeth (every gear)", "module"]
    mats = client.get(f"{API}/materials", headers=auth).json()["items"]
    assert any(m["id"] == "brass_c360" for m in mats)


def test_parse_asks_for_the_module_and_merges_the_answer(
    client: TestClient, auth: dict[str, str]
) -> None:
    first = client.post(f"{API}/parse", headers=auth, json={"text": DIRECTIVE}).json()
    assert first["modeling_request"] and first["missing"] == ["module"]
    assert first["request"] is None and "module" in first["question"]
    second = client.post(
        f"{API}/parse", headers=auth, json={"text": "2 mm", "pending": first["parsed"]}
    ).json()
    assert second["missing"] == [] and second["request"]["teeth"] == [24, 36]


def test_scene_lifecycle_through_the_tool_service(
    client: TestClient, auth: dict[str, str], ctx: AppContext
) -> None:
    made = _create(client, auth)
    assert made.status_code == 201, made.text
    body = made.json()
    assert body["execution"]["status"] == "completed", body
    out = body["output"]
    sid = out["scene_id"]
    assert out["overview"]["meshed"] is True
    assert out["overview"]["ratio"] == -24 / 36
    assert "not a structural" in out["data"]["explanation"]["en"]

    got = client.get(f"{API}/scenes/{sid}", headers=auth).json()
    assert got["document"]["schema"] == "reality.scene.v1"
    assert got["state"]["request"]["sources"]["module_mm"] == "user"

    geo = client.get(f"{API}/scenes/{sid}/geometry", headers=auth).json()
    gear = geo["components"]["gear_1"]
    assert gear["mesh"]["valid"]
    idx = base64.b64decode(gear["buffers"]["indices"])
    assert len(struct.unpack(f"<{len(idx) // 4}I", idx)) == gear["mesh"]["triangles"] * 3

    st = client.get(f"{API}/scenes/{sid}/state", headers=auth, params={"t": 1.0}).json()
    rates = {k: v["rate"] for k, v in st["joints"].items()}
    assert rates["j_shaft_2"] / rates["j_shaft_1"] == -24 / 36

    ed = client.post(
        f"{API}/scenes/{sid}/edit",
        headers=auth,
        json={
            "edits": [
                {"op": "set_parameter", "id": "z1", "value": 30},
                {"op": "set_material", "component": "gear_2", "material": "acetal_pom"},
            ],
            "reason": "test",
        },
    ).json()
    assert ed["execution"]["status"] == "completed", ed
    assert ed["output"]["scene_version"] == 2
    assert ed["output"]["data"]["changes"]["gear_1"] == "regenerated"

    sim = client.post(f"{API}/scenes/{sid}/simulate", headers=auth, json={}).json()
    assert sim["output"]["data"]["ok"] is True
    assert sim["output"]["data"]["validation"]["status"] == "verified_analytically"
    cfd = client.post(
        f"{API}/scenes/{sid}/simulate", headers=auth, json={"solver": "fluid.cfd"}
    ).json()
    assert cfd["output"]["data"]["ok"] is False
    assert "not implemented" in cfd["output"]["data"]["errors"][0].replace("no solver is", "not")

    versions = client.get(f"{API}/scenes/{sid}/versions", headers=auth).json()["items"]
    assert [v["scene_version"] for v in versions] == [1, 2]
    assert versions[1]["changes"]["components"]["gear_2"] == "regenerated"

    actions = [e.action for e in ctx.guardian.audit.recent(200)]
    assert "reality.create.request" in actions and "reality.update.request" in actions

    assert client.delete(f"{API}/scenes/{sid}", headers=auth).status_code == 204
    assert client.get(f"{API}/scenes/{sid}", headers=auth).status_code == 404


def test_invalid_requests_are_rejected_safely(client: TestClient, auth: dict[str, str]) -> None:
    bad_schema = _create(client, auth, {"teeth": [24, 36], "module_mm": 2, "code": "x"})
    assert bad_schema.status_code == 422
    too_close = _create(client, auth, {**REQ, "centre_distance_mm": 59}).json()
    assert too_close["execution"]["status"] == "failed"
    assert "interfere" in too_close["execution"]["error"]["message"]
    sid = _create(client, auth).json()["output"]["scene_id"]
    exec_edit = client.post(
        f"{API}/scenes/{sid}/edit",
        headers=auth,
        json={"edits": [{"op": "exec", "code": "import os"}], "reason": "x"},
    )
    assert exec_edit.status_code == 422
    derived = client.post(
        f"{API}/scenes/{sid}/edit",
        headers=auth,
        json={"edits": [{"op": "set_parameter", "id": "ratio_overall", "value": 1}], "reason": "x"},
    ).json()
    assert derived["execution"]["status"] == "failed"


def test_agents_cannot_create_scenes_or_change_dimensions(ctx: AppContext) -> None:
    tools = ctx.tools

    async def go() -> tuple[Any, Any, Any]:
        made = await tools.submit("reality.create", {"request": REQ}, actor="agent:designer")
        own = await tools.submit("reality.create", {"request": REQ}, actor="user:owner")
        sid = own.result["output"]["scene_id"]
        edit = await tools.submit(
            "reality.update",
            {
                "scene_id": sid,
                "edits": [{"op": "set_parameter", "id": "module", "value": 3}],
                "reason": "agent",
            },
            actor="agent:designer",
        )
        return made, own, edit

    made, own, edit = asyncio.run(go())
    assert made.status == "failed" and made.error["code"] == "forbidden"
    assert own.status == "completed"
    assert edit.status == "failed" and edit.error["code"] == "forbidden"


# ---- Core ----------------------------------------------------------------------------------


class Sink:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    async def __call__(self, event: dict[str, Any]) -> None:
        self.events.append(event)

    def of(self, kind: str) -> list[dict[str, Any]]:
        return [e for e in self.events if e["type"] == kind]


def _say(
    ctx: AppContext, sink: Sink, rid: str, text: str, conversation_id: str | None = None
) -> Any:
    cmd = ChatCommand(request_id=rid, content=text, conversation_id=conversation_id)
    return asyncio.run(ctx.core.handle(cmd, sink))


def test_core_asks_for_the_module_then_builds_the_scene(ctx: AppContext) -> None:
    assert ctx.core.modeling is not None
    sink = Sink()
    first = _say(ctx, sink, "req-reality-01", DIRECTIVE)
    assert first.state is TaskState.WAITING_FOR_CLARIFICATION
    q = sink.of("chat.clarification")[0]
    assert q["error"]["code"] == "reality_needs_input" and q["error"]["fields"] == ["module"]
    assert sink.of("reality.intent")[0]["parsed"]["teeth"] == {"1": 24, "2": 36}

    second = _say(ctx, sink, "req-reality-02", "2 mm", first.conversation_id)
    assert second.state is TaskState.COMPLETED, second.error
    scene = sink.of("reality.scene")[0]
    assert scene["overview"]["teeth"] == [24, 36] and scene["overview"]["meshed"]
    assert sink.of("chat.complete")[-1]["verification"]["status"] == "passed"
    assert "-0.6667" in second.text

    # the stored answer says it was generated by rules, not a model
    row = ctx.tools.base.reality.get(scene["scene_id"])
    assert row is not None and row.conversation_id == first.conversation_id
    with ctx.db.read() as uow:
        msgs = list(uow.messages.list(first.conversation_id, after_seq=0, limit=10))
    answer = msgs[-1]
    assert answer.role == "assistant"
    assert answer.metadata["generated_by"].endswith("(not a model)")
    assert answer.metadata["scene_id"] == scene["scene_id"]


def test_core_builds_directly_when_everything_is_given(ctx: AppContext) -> None:
    sink = Sink()
    out = _say(ctx, sink, "req-reality-03", DIRECTIVE + " Use a module of 2 mm.")
    assert out.state is TaskState.COMPLETED
    assert sink.of("reality.scene")


def test_core_reports_an_impossible_assembly_instead_of_building_it(ctx: AppContext) -> None:
    sink = Sink()
    out = _say(
        ctx,
        sink,
        "req-reality-04",
        "make two gears with 24 and 36 teeth, module 2 mm, centre distance 59 mm",
    )
    assert out.state is TaskState.BLOCKED
    assert "interfere" in sink.of("chat.blocked")[0]["text"]
    assert not sink.of("reality.scene")


def test_core_leaves_ordinary_questions_alone(ctx: AppContext) -> None:
    sink = Sink()
    out = _say(ctx, sink, "req-reality-05", "What is a gear ratio?")
    assert not sink.of("reality.intent")
    assert not sink.of("reality.scene")
    assert out.state is not TaskState.WAITING_FOR_CLARIFICATION or not any(
        e["error"].get("code") == "reality_needs_input" for e in sink.of("chat.clarification")
    )


def test_core_in_arabic(ctx: AppContext) -> None:
    sink = Sink()
    first = _say(ctx, sink, "req-reality-06", "أنشئ ترسين: الترس الأول ٢٤ سنًا والترس الثاني ٣٦ سنًا")
    assert first.state is TaskState.WAITING_FOR_CLARIFICATION
    assert "الموديول" in sink.of("chat.clarification")[0]["text"]
    second = _say(ctx, sink, "req-reality-07", "استخدم القيم القياسية", first.conversation_id)
    assert second.state is TaskState.COMPLETED
    overview = sink.of("reality.scene")[0]["overview"]
    assert "module" in overview["assumed"] and overview["module_mm"] == 2
