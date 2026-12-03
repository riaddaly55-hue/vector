"""Conversation streaming over WebSocket, plus read-only Core task endpoints.

WebSocket ``/api/v1/chat`` (protocol ``vector.chat.v1``). The API token travels as a
WebSocket subprotocol (``token.<token>``), never in the URL, and is checked, together with
Host/Origin (gateway middleware), before the connection is accepted.

Client -> server (JSON text frames):
  {"type": "chat.send", "request_id": "...", "content": "...", "conversation_id"?, ...}
  {"type": "chat.cancel", "request_id": "..."}
  {"type": "ping"}
Server -> client: ``ready``, ``task.state``, ``task.understanding``, ``task.context``,
``task.route``, ``chat.delta``, ``chat.complete``, ``chat.incomplete``, ``chat.blocked``,
``chat.clarification``, ``chat.failed``, ``chat.cancelled``, ``chat.duplicate``, ``pong``,
``error``. Every task event carries ``request_id``, ``task_id`` and ``conversation_id``.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query, WebSocket
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError
from starlette.websockets import WebSocketDisconnect, WebSocketState

from vector.api.auth import tokens_match
from vector.api.data import Ctx
from vector.core import ChatCommand
from vector.core.orchestrator import REQUEST_ID
from vector.core.understanding import OutputFormat
from vector.router.types import Privacy

log = logging.getLogger(__name__)

CHAT_PROTOCOL = "vector.chat.v1"
MAX_FRAME_CHARS = 400_000


class _Send(ChatCommand):
    model_config = ConfigDict(extra="forbid", frozen=True)
    type: Literal["chat.send"]


class _Cancel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["chat.cancel"]
    request_id: str = Field(pattern=REQUEST_ID)


class _Ping(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["ping"]


_Inbound = TypeAdapter(Annotated[_Send | _Cancel | _Ping, Field(discriminator="type")])


class UnderstandBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content: str = Field(min_length=1, max_length=200_000)
    privacy: Privacy | None = None
    output_format: OutputFormat | None = None


async def chat_socket(ws: WebSocket) -> None:
    c: Any = ws.app.state.ctx
    offered = ws.scope.get("subprotocols", [])
    supplied = next((p[6:] for p in offered if p.startswith("token.")), None)
    if CHAT_PROTOCOL not in offered or not tokens_match(supplied, c.token):
        await ws.close(code=1008, reason="invalid token")
        return
    if not c.settings.chat_enabled:
        c.guardian.audit.append("user:owner", "chat.connect", "denied", {"reason": "disabled"})
        await ws.close(code=1008, reason="chat is disabled in this profile")
        return
    await ws.accept(subprotocol=CHAT_PROTOCOL)
    c.guardian.audit.append("user:owner", "chat.connect", "ok", {})
    lock = asyncio.Lock()
    running: dict[str, asyncio.Task[Any]] = {}
    limit = c.settings.chat_max_concurrent_per_connection

    async def send(event: dict[str, Any]) -> None:
        if ws.client_state is not WebSocketState.CONNECTED:
            raise ConnectionError("socket closed")
        async with lock:
            await ws.send_text(json.dumps(event, ensure_ascii=False, default=str))

    await send({"type": "ready", "protocol": CHAT_PROTOCOL, "max_concurrent": limit})
    try:
        while True:
            raw = await ws.receive_text()
            if len(raw) > MAX_FRAME_CHARS:
                await send({"type": "error", "code": "frame_too_large"})
                continue
            try:
                msg = _Inbound.validate_json(raw)
            except ValidationError as exc:
                await send(
                    {
                        "type": "error",
                        "code": "invalid_message",
                        "detail": [
                            {"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()[:5]
                        ],
                    }
                )
                continue
            if isinstance(msg, _Ping):
                await send({"type": "pong"})
            elif isinstance(msg, _Cancel):
                task = running.get(msg.request_id)
                if task is None:
                    await send(
                        {"type": "error", "code": "not_running", "request_id": msg.request_id}
                    )
                else:
                    task.cancel()
            else:
                if msg.request_id in running:
                    await send(
                        {"type": "chat.duplicate", "request_id": msg.request_id, "state": "running"}
                    )
                    continue
                if len(running) >= limit:
                    await send(
                        {"type": "error", "code": "too_many_requests", "request_id": msg.request_id}
                    )
                    continue
                cmd = ChatCommand(**msg.model_dump(exclude={"type"}))
                task = asyncio.create_task(c.core.handle(cmd, send))
                running[cmd.request_id] = task
                task.add_done_callback(_forget(running, cmd.request_id))
    except WebSocketDisconnect:
        pass
    finally:
        # Connection cleanup: unfinished requests are cancelled (and recorded as such).
        tasks = list(running.values())
        for task in tasks:
            task.cancel()
        for task in tasks:
            with contextlib.suppress(BaseException):
                await task


def _forget(running: dict[str, asyncio.Task[Any]], request_id: str) -> Any:
    def done(_task: asyncio.Task[Any]) -> None:
        running.pop(request_id, None)

    return done


def build_router(api_prefix: str, deps: list[Any]) -> APIRouter:
    router = APIRouter(prefix=f"{api_prefix}/core", dependencies=deps)

    @router.post("/understand")
    def understand(body: UnderstandBody, c: Ctx) -> dict[str, Any]:
        """Run Input Understanding only: no model call, nothing stored."""
        u = c.core.understand(body.content, privacy=body.privacy, output_format=body.output_format)
        return dict(u.model_dump(mode="json"))

    @router.get("/tasks")
    def tasks(
        c: Ctx,
        conversation_id: Annotated[str | None, Query(max_length=64)] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict[str, Any]:
        items = c.core.tasks(conversation_id=conversation_id, limit=limit, offset=offset)
        return {
            "items": [
                t.model_dump(mode="json", exclude={"understanding", "context_manifest"})
                for t in items
            ]
        }

    @router.get("/tasks/{task_id}")
    def task(task_id: str, c: Ctx) -> dict[str, Any]:
        found = c.core.task(task_id)
        if found is None:
            raise HTTPException(status_code=404, detail="task not found")
        record, events = found
        return {
            **record.model_dump(mode="json"),
            "events": [e.model_dump(mode="json") for e in events],
        }

    return router
