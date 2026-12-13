"""Reality Engine REST routes (token required; the token holder is the owner).

Creating a scene, editing it and running a solver go through the tool service, so Guardian
decides them (``reality.modeling``) and each has an audit record. Reading a scene, its
versions, its geometry buffers and its motion state reads the store: geometry is regenerated
deterministically from the stored document. ``/parse`` runs the deterministic request parser on
a sentence and stores nothing.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from vector.api.data import Ctx
from vector.core.modeling import ModelingResult
from vector.reality import SCHEMA, TOOL_IDS
from vector.reality import materials as MAT
from vector.reality import request as RQ
from vector.reality import scene as SC
from vector.reality import simulation as SIM
from vector.reality.templates import DEFAULTS
from vector.tools import RealityService, ToolError
from vector.tools.reality import (
    CREATE,
    NOTE,
    SIMULATE,
    UPDATE,
    CreateArgs,
    SimulateArgs,
    UpdateArgs,
    overview,
)

ACTOR = "user:owner"


class UpdateBody(UpdateArgs):
    scene_id: str | None = None  # type: ignore[assignment]  # taken from the path


class SimulateBody(SimulateArgs):
    scene_id: str | None = None  # type: ignore[assignment]


class ParseBody(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    lang: str = Field(default="en", pattern="^(en|ar)$")
    pending: dict[str, Any] | None = None  # a previous parse result's "parsed", to merge


class ToolModelingPort:
    """The Core's modelling port: ``reality.create`` through the tool service, so Guardian
    decides and audits every scene the Core creates on the user's behalf."""

    def __init__(self, tools: Any, guardian: Any, *, enabled: bool) -> None:
        self.tools = tools
        self.guardian = guardian
        self.enabled = enabled

    async def create(
        self, request: dict[str, Any], *, actor: str, conversation_id: str, task_id: str
    ) -> ModelingResult:
        if not self.enabled:
            return ModelingResult(
                "refused", error={"message": "tools are disabled in this profile"}
            )
        args = {
            "request": request,
            "conversation_id": conversation_id,
            "reason": "requested in a conversation",
        }
        try:
            rec = await self.tools.submit(CREATE, args, actor=actor, origin={"core": task_id})
        except ToolError as exc:
            return ModelingResult("refused", error=exc.to_dict())
        self.guardian.audit.append(
            actor, f"{CREATE}.request", rec.status, {"execution_id": rec.id, "core": task_id}
        )
        out = (rec.result or {}).get("output") or {}
        data = out.get("data") or {}
        return ModelingResult(
            rec.status,
            scene_id=out.get("scene_id"),
            overview=out.get("overview") or {},
            explanation=data.get("explanation") or {},
            execution_id=rec.id,
            error=rec.error or {},
        )


def reality(c: Any) -> RealityService:
    svc: RealityService | None = c.tools.base.reality
    if svc is None:
        raise HTTPException(
            status_code=503,
            detail={"code": "reality_unavailable", "message": "the reality engine is off"},
        )
    return svc


def _brief(r: Any) -> dict[str, Any]:
    return {
        "scene_id": r.id,
        "name": r.name,
        "template": r.template,
        "scene_version": r.scene_version,
        "digest": r.digest,
        "actor": r.actor,
        "created_at": r.created_at.isoformat(),
        "updated_at": r.updated_at.isoformat(),
    }


def build_router(api_prefix: str, deps: list[Any]) -> APIRouter:
    router = APIRouter(prefix=f"{api_prefix}/reality", dependencies=deps)

    def enabled(c: Any) -> None:
        if not c.settings.tools_enabled:
            raise HTTPException(
                status_code=403,
                detail={"code": "tools_disabled", "message": "tools are disabled in this profile"},
            )

    def fail(exc: ToolError) -> HTTPException:
        return HTTPException(status_code=exc.status, detail=exc.to_dict())

    async def run(c: Any, tool_id: str, args: dict[str, Any]) -> dict[str, Any]:
        enabled(c)
        reality(c)
        try:
            rec = await c.tools.submit(tool_id, args, actor=ACTOR, origin={"api": "reality"})
        except ToolError as exc:
            raise fail(exc) from exc
        c.guardian.audit.append(ACTOR, f"{tool_id}.request", rec.status, {"execution_id": rec.id})
        return {
            "execution": {
                "id": rec.id,
                "status": rec.status,
                "approval_id": rec.approval_id,
                "error": rec.error or None,
            },
            "output": (rec.result or {}).get("output"),
        }

    def row(c: Any, scene_id: str) -> Any:
        r = reality(c).get(scene_id)
        if r is None:
            raise HTTPException(
                status_code=404, detail={"code": "not_found", "message": "no such scene"}
            )
        return r

    @router.get("/capabilities")
    def capabilities() -> dict[str, Any]:
        return {
            "tools": list(TOOL_IDS),
            "schema": SCHEMA,
            "templates": ["gear_train"],
            "generators": ["spur_gear", "shaft", "box", "plate"],
            "joints": ["fixed", "revolute", "prismatic"],
            "couplings": ["external_spur"],
            "defaults": {k: {"value": v[0], "reason": v[1]} for k, v in DEFAULTS.items()},
            "critical_inputs": ["teeth (every gear)", "module"],
            "conventions": {
                "units": "SI (metres, radians, seconds, kilograms)",
                "axes": "right-handed, Z up (a glTF viewer rotates the root -90° about X)",
                "rotation": "unit quaternion (x, y, z, w)",
            },
            "limits": {
                "components": SC.MAX_COMPONENTS,
                "parameters": SC.MAX_PARAMETERS,
                "gears": 12,
            },
            "not_supported": [
                "3D booleans (no solid kernel integrated)",
                "helical, bevel, worm and internal gears",
                "profile shift",
                "trochoidal root fillet (radial flank below the base circle)",
                "dynamics, contact forces, friction, stresses",
            ],
            "solvers": SIM.catalogue(),
            "note": NOTE,
        }

    @router.get("/materials")
    def materials() -> dict[str, Any]:
        return {
            "items": [m.model_dump(mode="json") for m in MAT.LIBRARY.values()],
            "aliases": MAT.ALIASES,
        }

    @router.get("/solvers")
    def solvers() -> dict[str, Any]:
        return {"items": SIM.catalogue()}

    @router.post("/parse")
    def parse(b: ParseBody) -> dict[str, Any]:
        """Deterministic parse of a sentence (or an answer merged with a pending parse)."""
        if b.pending is not None:
            try:
                p = RQ.merge(RQ.Parsed.from_dict(b.pending), b.text)
            except (TypeError, ValueError) as exc:
                raise HTTPException(
                    status_code=422, detail={"code": "invalid_pending", "message": str(exc)}
                ) from exc
        else:
            p = RQ.parse(b.text)
        missing = p.missing()
        out: dict[str, Any] = {
            "modeling_request": b.pending is not None or RQ.is_modeling_request(b.text),
            "parsed": p.as_dict(),
            "missing": missing,
            "question": RQ.question(p, b.lang) if missing else None,
            "request": None,
            "errors": [],
        }
        if not missing:
            try:
                out["request"] = p.to_request().model_dump(mode="json")
            except ValueError as exc:
                out["errors"] = [str(exc)]
        return out

    @router.post("/scenes", status_code=201)
    async def create(c: Ctx, b: CreateArgs) -> dict[str, Any]:
        return await run(c, CREATE, b.model_dump(mode="json", exclude_none=True))

    @router.get("/scenes")
    def list_(
        c: Ctx,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict[str, Any]:
        return {"items": [_brief(r) for r in reality(c).list(limit=limit, offset=offset)]}

    @router.get("/scenes/{scene_id}")
    def get(c: Ctx, scene_id: str) -> dict[str, Any]:
        r = row(c, scene_id)
        return {**_brief(r), "overview": overview(r), "document": r.document, "state": r.state}

    @router.get("/scenes/{scene_id}/geometry")
    def geometry(c: Ctx, scene_id: str) -> dict[str, Any]:
        """Render buffers for every component, regenerated from the stored document."""
        r = row(c, scene_id)
        try:
            built = reality(c).build(r)
        except ToolError as exc:
            raise fail(exc) from exc
        return {"scene_id": r.id, **built.summary(buffers=True)}

    @router.get("/scenes/{scene_id}/state")
    def state(
        c: Ctx, scene_id: str, t: Annotated[float, Query(ge=-1e7, le=1e7)] = 0.0
    ) -> dict[str, Any]:
        row(c, scene_id)
        try:
            return reality(c).motion_state(scene_id, t)
        except ToolError as exc:
            raise fail(exc) from exc

    @router.get("/scenes/{scene_id}/versions")
    def versions(c: Ctx, scene_id: str) -> dict[str, Any]:
        row(c, scene_id)
        return {"items": reality(c).inspect(scene_id, "versions")}

    @router.post("/scenes/{scene_id}/edit")
    async def edit(c: Ctx, scene_id: str, b: UpdateBody) -> dict[str, Any]:
        row(c, scene_id)
        data = b.model_dump(mode="json", exclude_none=True)
        data["scene_id"] = scene_id
        data["edits"] = [
            {k: v for k, v in e.items() if v is not None} for e in data.get("edits", [])
        ]
        return await run(c, UPDATE, data)

    @router.post("/scenes/{scene_id}/simulate")
    async def simulate(c: Ctx, scene_id: str, b: SimulateBody) -> dict[str, Any]:
        row(c, scene_id)
        data = b.model_dump(mode="json", exclude_none=True)
        data["scene_id"] = scene_id
        return await run(c, SIMULATE, data)

    @router.delete("/scenes/{scene_id}", status_code=204, response_model=None)
    def delete(c: Ctx, scene_id: str) -> None:
        enabled(c)
        try:
            reality(c).delete(scene_id, actor=ACTOR)
        except ToolError as exc:
            raise fail(exc) from exc
        c.guardian.audit.append(ACTOR, "reality.delete", "ok", {"scene_id": scene_id})

    return router
