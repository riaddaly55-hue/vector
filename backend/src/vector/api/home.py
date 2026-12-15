"""Smart-home REST routes (token required; the token holder is the owner). docs/smart-home.md.

Reads of the local registry and history are served directly. Everything that contacts a device
or a hub goes through the ToolService as a tool execution, so Guardian decides it:

* ``POST /home/status`` -> ``home.status``; ``POST /home/sync`` -> ``home.list`` (refresh);
* ``POST /home/commands`` -> ``home.command``. The response is the execution: usually
  ``awaiting_approval`` with its Guardian ``approval_id`` (always for real devices and high-risk
  device classes). The owner approves through ``/guardian/approvals/{id}`` and then runs it with
  ``POST /home/commands/{execution_id}/execute``. Nothing reaches the device before that.
* ``POST /home/automations/{id}/run`` proposes each action as a ``home.command`` carrying the
  automation id; every one of them waits for the owner's approval. There is no scheduler.

Every response says whether simulated devices are involved (``simulated`` plus a notice).
"""

from __future__ import annotations

import contextlib
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from vector.api.data import Ctx
from vector.home import SCHEDULER_ENABLED, AutomationSpec, HomeError, HomeService
from vector.home.model import ID_PATTERN, ROOM_PATTERN, Action, Safety
from vector.home.service import mark
from vector.tools import ToolError, ToolService
from vector.tools.home import COMMAND, LIST, STATUS

ACTOR = "user:owner"


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CommandBody(_Body):
    device_id: str = Field(pattern=ID_PATTERN)
    action: Action
    value: float | None = None
    conversation_id: str | None = Field(default=None, max_length=64)


class StatusBody(_Body):
    device_ids: list[Annotated[str, Field(pattern=ID_PATTERN)]] = Field(min_length=1, max_length=20)


class SyncBody(_Body):
    adapter: Literal["simulator", "home_assistant"] | None = None


class DeviceEditBody(_Body):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    room_id: str | None = Field(default=None, pattern=ROOM_PATTERN)
    safety: Safety | None = None


def home(c: Any) -> HomeService:
    svc: HomeService | None = getattr(c, "home", None)
    if svc is None:
        raise HTTPException(503, {"code": "unavailable", "message": "smart home not configured"})
    return svc


def tools(c: Any) -> ToolService:
    t: ToolService = c.tools
    return t


def _fail(exc: HomeError | ToolError) -> HTTPException:
    return HTTPException(exc.status, exc.to_dict())


def build_router(api_prefix: str, deps: list[Any]) -> APIRouter:
    router = APIRouter(prefix=f"{api_prefix}/home", dependencies=deps)

    def require_enabled(c: Any) -> None:
        if not c.settings.tools_enabled:
            raise HTTPException(
                403,
                {"code": "tools_disabled", "message": "tool execution is disabled in this profile"},
            )

    def view(c: Any, execution_id: str, simulated: bool) -> dict[str, Any]:
        out = tools(c).view(execution_id)
        return {**mark(simulated), "execution": out}

    async def submit(c: Any, tool_id: str, args: dict[str, Any], **kw: Any) -> str:
        try:
            rec = await tools(c).submit(tool_id, args, actor=ACTOR, **kw)
        except ToolError as exc:
            c.guardian.audit.append(ACTOR, f"home.propose:{tool_id}", "refused", {"code": exc.code})
            raise _fail(exc) from exc
        return rec.id

    @router.get("")
    def overview(c: Ctx) -> dict[str, Any]:
        listing = home(c).list_devices()
        return {
            **mark(listing["simulated"]),
            "adapters": listing["adapters"],
            "devices": len(listing["devices"]),
            "rooms": len(listing["rooms"]),
            "automation_scheduler_enabled": SCHEDULER_ENABLED,
            "execution_enabled": c.settings.tools_enabled,
        }

    @router.get("/devices")
    def devices(c: Ctx) -> dict[str, Any]:
        """The registry and last stored states (no device is contacted)."""
        return home(c).list_devices()

    @router.patch("/devices/{device_id}")
    def edit_device(c: Ctx, device_id: str, body: DeviceEditBody) -> dict[str, Any]:
        if not c.settings.admin_actions_enabled:
            raise HTTPException(403, {"code": "admin_actions_disabled"})
        try:
            d = home(c).update_device(
                device_id, actor=ACTOR, name=body.name, room_id=body.room_id, safety=body.safety
            )
        except HomeError as exc:
            raise _fail(exc) from exc
        return {**mark(d.simulated), "device": d.public()}

    @router.get("/devices/{device_id}/history")
    def history(
        c: Ctx, device_id: str, limit: Annotated[int, Query(ge=1, le=500)] = 50
    ) -> dict[str, Any]:
        try:
            return home(c).history(device_id, limit)
        except HomeError as exc:
            raise _fail(exc) from exc

    @router.post("/status")
    async def status(c: Ctx, body: StatusBody) -> dict[str, Any]:
        require_enabled(c)
        try:
            sim = any(home(c).device(d).simulated for d in body.device_ids)
        except HomeError as exc:
            raise _fail(exc) from exc
        eid = await submit(c, STATUS, {"device_ids": body.device_ids})
        return view(c, eid, sim)

    @router.post("/sync")
    async def sync(c: Ctx, body: SyncBody) -> dict[str, Any]:
        require_enabled(c)
        args: dict[str, Any] = {"refresh": True}
        if body.adapter:
            args["adapter"] = body.adapter
        eid = await submit(c, LIST, args)
        sim = body.adapter in (None, "simulator") and "simulator" in home(c).adapters
        return view(c, eid, sim)

    @router.post("/commands", status_code=201)
    async def propose_command(c: Ctx, body: CommandBody) -> dict[str, Any]:
        """Propose a device command. Returns the tool execution (usually awaiting approval)."""
        require_enabled(c)
        try:
            device = home(c).device(body.device_id)
        except HomeError as exc:
            raise _fail(exc) from exc
        args: dict[str, Any] = {"device_id": body.device_id, "action": body.action}
        if body.value is not None:
            args["value"] = body.value
        eid = await submit(c, COMMAND, args, origin={"conversation_id": body.conversation_id})
        return view(c, eid, device.simulated)

    @router.post("/commands/{execution_id}/execute")
    async def execute(c: Ctx, execution_id: str) -> dict[str, Any]:
        """Run a command whose Guardian approval the owner granted."""
        require_enabled(c)
        try:
            rec = tools(c).get_record(execution_id)
            if rec.tool_id != COMMAND:
                raise HTTPException(404, {"code": "not_found", "message": "not a home command"})
            done = await tools(c).execute_approved(execution_id, by=ACTOR)
        except ToolError as exc:
            c.guardian.audit.append(
                ACTOR, "home.execute", "refused", {"execution_id": execution_id, "code": exc.code}
            )
            raise _fail(exc) from exc
        sim = False
        with contextlib.suppress(HomeError):
            sim = home(c).device(str(rec.arguments.get("device_id"))).simulated
        return view(c, done.id, sim)

    @router.get("/commands")
    def commands(c: Ctx, limit: Annotated[int, Query(ge=1, le=500)] = 50) -> dict[str, Any]:
        return home(c).commands(limit)

    # ---- automations ---------------------------------------------------------------------

    @router.get("/automations")
    def automations(c: Ctx) -> dict[str, Any]:
        items = home(c).automations()
        sim = any(a.device_id.startswith("sim.") for x in items for a in x.actions)
        return {
            **mark(sim),
            "scheduler_enabled": SCHEDULER_ENABLED,
            "items": [x.model_dump(mode="json") for x in items],
        }

    @router.post("/automations", status_code=201)
    def create_automation(c: Ctx, body: AutomationSpec) -> dict[str, Any]:
        try:
            auto = home(c).create_automation(body, actor=ACTOR)
        except HomeError as exc:
            raise _fail(exc) from exc
        sim = any(a.device_id.startswith("sim.") for a in auto.actions)
        return {**mark(sim), "automation": auto.model_dump(mode="json")}

    @router.delete("/automations/{automation_id}")
    def delete_automation(c: Ctx, automation_id: str) -> dict[str, Any]:
        try:
            gone = home(c).delete_automation(automation_id, actor=ACTOR)
        except HomeError as exc:
            raise _fail(exc) from exc
        if not gone:
            raise HTTPException(404, {"code": "not_found"})
        return {"deleted": True, "simulated": False}

    @router.post("/automations/{automation_id}/evaluate")
    def evaluate(c: Ctx, automation_id: str) -> dict[str, Any]:
        try:
            out = home(c).evaluate_automation(automation_id, datetime.now().astimezone())
            auto = home(c).automation(automation_id)
        except HomeError as exc:
            raise _fail(exc) from exc
        return {**mark(any(a.device_id.startswith("sim.") for a in auto.actions)), **out}

    @router.post("/automations/{automation_id}/run", status_code=201)
    async def run_automation(c: Ctx, automation_id: str) -> dict[str, Any]:
        """Propose every action for the owner's approval (nothing runs before that)."""
        require_enabled(c)
        try:
            auto = home(c).automation(automation_id)
        except HomeError as exc:
            raise _fail(exc) from exc
        executions = []
        for action in auto.actions:
            args: dict[str, Any] = {
                "device_id": action.device_id,
                "action": action.command.action,
                "automation_id": auto.id,
            }
            if action.command.value is not None:
                args["value"] = action.command.value
            eid = await submit(c, COMMAND, args, origin={"request_id": f"automation-{auto.id}"})
            executions.append(tools(c).view(eid))
        sim = any(a.device_id.startswith("sim.") for a in auto.actions)
        return {**mark(sim), "automation_id": auto.id, "executions": executions}

    return router
