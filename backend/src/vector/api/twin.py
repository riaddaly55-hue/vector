"""Digital-twin WebSocket (Directive #5 item E; protocol in docs/twin-api.md).

WebSocket ``/api/v1/twin/ws`` (subprotocol ``vector.twin.v1``). As for the chat socket, the API
token travels as a subprotocol (``token.<token>``), never in the URL, and is checked before the
connection is accepted (Host/Origin are checked by the gateway middleware).

Guardian: opening a session and every ``load`` are decided as ``forge.twin`` (R1, see
``vector.guardian.models``); loading the ``robot_arm`` preset also runs the ``forge.multibody``
tool (``forge.compute``, R0) through the tool service, which exports the CAD assembly to a model.
The other commands (targets, gains, step, run, pause, reset, state) only change the simulated
state inside the session's sandboxed worker; they are validated and rate-limited, and their
count is audited when the session closes.
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib.util
import json
import logging
import time
from typing import Any

import anyio
from fastapi import FastAPI, WebSocket
from pydantic import ValidationError
from starlette.websockets import WebSocketDisconnect, WebSocketState

from vector.api.auth import tokens_match
from vector.forge.twin import (
    PRESETS,
    LoadCmd,
    TwinCommand,
    TwinError,
    TwinManager,
    TwinSession,
    preset_model,
)
from vector.guardian.models import USER, ActionRequest, CapabilityRequest, Risk

log = logging.getLogger(__name__)

TWIN_PROTOCOL = "vector.twin.v1"
CAPABILITY = "forge.twin"
MAX_FRAME_CHARS = 400_000


def manager(app: FastAPI) -> TwinManager:
    mgr = getattr(app.state, "twin_manager", None)
    if mgr is None:
        mgr = TwinManager()
        app.state.twin_manager = mgr
    out: TwinManager = mgr
    return out


async def close_all(app: FastAPI) -> None:
    mgr = getattr(app.state, "twin_manager", None)
    if mgr is not None:
        await mgr.close_all()


def _decide(c: Any, tool: str, scope: str, summary: str) -> dict[str, Any] | None:
    """Guardian's decision; None when allowed, else the error event to send."""
    request = ActionRequest(
        tool=tool,
        capabilities=(CapabilityRequest(name=CAPABILITY, scope=scope),),
        risk=Risk.R1,
        summary=summary[:500],
        sandboxed=True,
    )
    decision = c.guardian.authorize(USER, request)
    if decision.allowed:
        return None
    return {
        "type": "error",
        "code": "approval_required" if decision.approval_id else "guardian_denied",
        "message": f"Guardian: {decision.reason}"
        + (f" (approval {decision.approval_id})" if decision.approval_id else ""),
        "approval_id": decision.approval_id,
    }


async def _robot_arm_model(c: Any, params: dict[str, float]) -> dict[str, Any]:
    """Export the generic robot-arm template to a model (CAD masses) via forge.multibody."""
    args = {
        "kind": "assembly",
        "analysis": "export",
        "assembly": {"template": "robot_arm", "params": params},
    }
    rec = await c.tools.submit("forge.multibody", args, actor="user:owner", origin={"api": "twin"})
    out = (rec.result or {}).get("output") or {}
    model = (out.get("data") or {}).get("model")
    if rec.status != "completed" or not isinstance(model, dict):
        detail = rec.error or (out.get("data") or {}).get("error") or {}
        raise TwinError("export_failed", f"the robot-arm export did not complete: {detail}")
    return model


async def twin_socket(ws: WebSocket) -> None:
    c: Any = ws.app.state.ctx
    offered = ws.scope.get("subprotocols", [])
    supplied = next((p[6:] for p in offered if p.startswith("token.")), None)
    if TWIN_PROTOCOL not in offered or not tokens_match(supplied, c.token):
        await ws.close(code=1008, reason="invalid token")
        return
    if not c.settings.tools_enabled or not getattr(c.settings, "forge_enabled", True):
        c.guardian.audit.append("user:owner", "twin.connect", "denied", {"reason": "disabled"})
        await ws.close(code=1008, reason="tools are disabled in this profile")
        return
    await ws.accept(subprotocol=TWIN_PROTOCOL)
    lock = asyncio.Lock()

    async def send(event: dict[str, Any]) -> None:
        if ws.client_state is not WebSocketState.CONNECTED:
            raise ConnectionError("socket closed")
        async with lock:
            await ws.send_text(json.dumps(event, ensure_ascii=False, default=str))

    if importlib.util.find_spec("mujoco") is None:
        await send(
            {
                "type": "error",
                "code": "dependency_unavailable",
                "message": "MuJoCo is not installed (backend 'forge' extra)",
            }
        )
        await ws.close(code=1011)
        return
    refused = _decide(
        c,
        "twin.session",
        "session",
        "open a digital-twin session (MuJoCo in a sandboxed worker; simulation only, no devices)",
    )
    if refused:
        await send(refused)
        await ws.close(code=1008, reason="refused by Guardian")
        return
    mgr = manager(ws.app)
    try:
        session = await mgr.open()
    except TwinError as exc:
        await send({"type": "error", "code": exc.code, "message": str(exc)})
        await ws.close(code=1013, reason=exc.code)
        return
    c.guardian.audit.append(
        "user:owner", "twin.connect", "ok", {"session": session.id, "isolation": session.isolation}
    )
    lim = mgr.limits
    await send(
        {
            "type": "ready",
            "protocol": TWIN_PROTOCOL,
            "session": session.id,
            "presets": list(PRESETS),
            "limits": {
                "session_s": lim.session_s,
                "idle_s": lim.idle_s,
                "max_commands_per_s": lim.max_commands_per_s,
                "max_bodies": 40,
            },
            "isolation": session.isolation,
            "engines": session.engines,
        }
    )
    reason = "client closed"
    pump = asyncio.create_task(_pump(session, send))
    try:
        reason = await _receive(ws, c, session, send, pump)
    except (WebSocketDisconnect, ConnectionError):
        # the client went away while we were answering it: an ordinary close, not a server error
        reason = "client closed"
    finally:
        # the worker must not outlive the connection, even when the handler is cancelled
        with anyio.CancelScope(shield=True):
            pump.cancel()
            with contextlib.suppress(BaseException):
                await pump
            await mgr.close(session)
            c.guardian.audit.append(
                "user:owner",
                "twin.close",
                "ok",
                {
                    "session": session.id,
                    "reason": reason,
                    "commands": session.commands,
                    "model": session.model_name,
                    "duration_s": round(time.monotonic() - session.started, 1),
                },
            )
            if ws.client_state is WebSocketState.CONNECTED:
                with contextlib.suppress(Exception):
                    await send({"type": "closed", "reason": reason})
                    await ws.close(code=1000)


async def _pump(session: TwinSession, send: Any) -> str:
    """Worker events → client, until the worker exits."""
    while True:
        try:
            event = await session.read()
        except TwinError as exc:
            await send({"type": "error", "code": exc.code, "message": str(exc)})
            continue
        if event is None:
            return "worker exited"
        await send(event)
        if event.get("type") == "bye":
            return str(event.get("reason", "worker exited"))


async def _receive(
    ws: WebSocket, c: Any, session: TwinSession, send: Any, pump: asyncio.Task[str]
) -> str:
    while True:
        why = session.expired()
        if why:
            return why
        if pump.done():
            return "worker exited"
        timeout = max(1.0, min(5.0, session.limits.idle_s))
        try:
            raw = await asyncio.wait_for(ws.receive_text(), timeout=timeout)
        except TimeoutError:
            continue
        except WebSocketDisconnect:
            return "client closed"
        if len(raw) > MAX_FRAME_CHARS:
            await send({"type": "error", "code": "frame_too_large"})
            continue
        if not session.rate_ok():
            await send(
                {"type": "error", "code": "rate_limited", "message": "too many commands per second"}
            )
            continue
        try:
            cmd = TwinCommand.validate_json(raw)
        except ValidationError as exc:
            cid = None
            with contextlib.suppress(Exception):
                cid = json.loads(raw).get("id")
            await send(
                {
                    "type": "error",
                    "id": cid if isinstance(cid, int | str) else None,
                    "code": "invalid_command",
                    "detail": [{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()[:5]],
                }
            )
            continue
        if isinstance(cmd, LoadCmd):
            try:
                model = await _load_model(c, session, cmd)
            except TwinError as exc:
                await send({"type": "error", "id": cmd.id, "code": exc.code, "message": str(exc)})
                continue
            session.model_name = str(model.get("name"))
            await session.send({"id": cmd.id, "cmd": "load", "model": model})
            continue
        try:
            await session.send(cmd.model_dump(mode="json", exclude_none=True))
        except TwinError as exc:
            await send({"type": "error", "id": cmd.id, "code": exc.code, "message": str(exc)})
            return "worker exited"


async def _load_model(c: Any, session: TwinSession, cmd: LoadCmd) -> dict[str, Any]:
    from vector.forge.multibody import ModelSpec

    what = cmd.preset or (cmd.model.name if cmd.model is not None else "model")
    # Guardian decides before any work (the robot_arm preset runs a forge export)
    refused = _decide(
        c, "twin.load", f"session:{session.id}", f"load model {what} into a digital-twin session"
    )
    if refused:
        raise TwinError(str(refused["code"]), str(refused["message"]))
    if cmd.preset == "robot_arm":
        model = await _robot_arm_model(c, dict(cmd.params))
    elif cmd.preset is not None:
        model = preset_model(cmd.preset, dict(cmd.params))
    else:
        assert cmd.model is not None
        model = cmd.model.model_dump(mode="json")
    ModelSpec.model_validate(model)  # every model is validated before the worker
    return model
