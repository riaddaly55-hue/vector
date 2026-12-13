"""Reality Engine tools (Day 4, Phase C): ``reality.create``, ``reality.get``, ``reality.update``,
``reality.state``, ``reality.simulate`` and ``reality.inspect``.

The engine (``vector.reality``) is a pure library. This service stores scene documents
(``reality_scene``) and every document version (``reality_version``, append-only) and keeps
what was derived from the latest build (pair analyses, mesh reports, motion laws, the request
with the source of every value, and a templated explanation).

Input is validated structured data only: a :class:`~vector.reality.templates.GearTrainRequest`
or a list of typed edit operations. No code, expression or file reaches the engine.

All tools need the R0 capability ``reality.modeling``. Only the user (``user:*`` actors,
including Core acting on the user's own message) can create a scene or change a dimension;
other actors (agents) may read, inspect, compute motion states and run solvers, and change
appearance (materials, visibility) only.

Geometry buffers are never stored: they are regenerated deterministically from the document
(with a bounded in-process cache) and served by the REST API.
"""

from __future__ import annotations

import builtins
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import Field

from vector.persistence.models import RealitySceneRow, RealityVersionRow
from vector.persistence.ports import Store
from vector.reality import TOOL_IDS
from vector.reality import engine as E
from vector.reality import kinematics as K
from vector.reality import request as RQ
from vector.reality import simulation as SIM
from vector.reality import templates as TPL
from vector.reality.scene import SceneDocument
from vector.tools.base import Args, Handler, Out, Tool, ToolContext, define
from vector.tools.models import Limits, ToolError

(CREATE, GET, UPDATE, STATE, SIMULATE, INSPECT) = TOOL_IDS
CAPABILITY = "reality.modeling"
SECTIONS = (
    "overview",
    "document",
    "parameters",
    "relationships",
    "components",
    "materials",
    "request",
    "versions",
    "solvers",
)
NOTE = (
    "Constrained kinematics of idealised rigid parts with validated involute geometry; not a "
    "dynamic, structural or manufacturing analysis. Appearance materials are visual; physical "
    "values are typical handbook figures."
)


def _user(actor: str) -> bool:
    return actor.startswith("user:")


def overview(row: RealitySceneRow) -> dict[str, Any]:
    doc = row.document
    params = {p["id"]: p for p in doc.get("parameters", [])}
    teeth = [int(params[k]["value"]) for k in sorted(params) if k[:1] == "z" and k[1:].isdigit()]
    teeth = [int(params[f"z{i}"]["value"]) for i in range(1, len(teeth) + 1)]
    analyses = row.state.get("analyses", [])
    return {
        "scene_id": row.id,
        "name": row.name,
        "template": row.template,
        "scene_version": row.scene_version,
        "digest": row.digest,
        "teeth": teeth,
        "module_mm": params.get("module", {}).get("value"),
        "ratio": params.get("ratio_overall", {}).get("value"),
        "meshed": bool(analyses) and all(a.get("meshed") for a in analyses),
        "contact_ratios": [a.get("contact_ratio") for a in analyses],
        "components": len(doc.get("components", [])),
        "warnings": row.state.get("warnings", []),
        "assumed": [
            p["id"]
            for p in doc.get("parameters", [])
            if p.get("source") in ("default", "assumed_by_request")
        ],
    }


class RealityService:
    """Stores scene documents and derives everything else from them."""

    def __init__(self, store: Store, *, clock: Callable[[], datetime] | None = None) -> None:
        self.store = store
        self._clock = clock or (lambda: datetime.now(UTC))

    # ---- storage ----------------------------------------------------------------------------

    def get(self, scene_id: str) -> RealitySceneRow | None:
        with self.store.read() as uow:
            return uow.reality.get_scene(scene_id)

    def require(self, scene_id: str) -> RealitySceneRow:
        row = self.get(scene_id)
        if row is None:
            raise ToolError("not_found", "scene not found", status=404)
        return row

    def list(self, *, limit: int = 50, offset: int = 0) -> builtins.list[RealitySceneRow]:
        with self.store.read() as uow:
            return list(uow.reality.scenes(limit=limit, offset=offset))

    def versions(self, scene_id: str) -> builtins.list[RealityVersionRow]:
        self.require(scene_id)
        with self.store.read() as uow:
            return list(uow.reality.versions(scene_id))

    def delete(self, scene_id: str, *, actor: str) -> None:
        if not _user(actor):
            raise ToolError("forbidden", "only the user can delete a scene", status=403)
        with self.store.transaction() as uow:
            if not uow.reality.delete_scene(scene_id):
                raise ToolError("not_found", "scene not found", status=404)

    def document(self, row: RealitySceneRow) -> SceneDocument:
        return SceneDocument.model_validate(row.document)

    def _state(
        self, doc: SceneDocument, analyses: builtins.list[dict[str, Any]], built: E.Built
    ) -> dict[str, Any]:
        summary = built.summary(buffers=False)
        return {
            "request": TPL.request_from_scene(doc).model_dump(mode="json"),
            "analyses": analyses,
            "build": {
                "components": summary["components"],
                "kinematics": summary["kinematics"],
                "timings_ms": summary["timings_ms"],
            },
            "warnings": [*built.warnings, *built.kinematics.warnings],
            "explanation": {
                "en": RQ.explain(doc, analyses, "en"),
                "ar": RQ.explain(doc, analyses, "ar"),
            },
        }

    def _version(
        self, row: RealitySceneRow, actor: str, reason: str, changes: dict[str, Any]
    ) -> RealityVersionRow:
        return RealityVersionRow(
            id=str(uuid.uuid4()),
            scene_id=row.id,
            scene_version=row.scene_version,
            digest=row.digest,
            actor=actor,
            reason=reason[:1000],
            changes=changes,
            document=row.document,
            created_at=self._clock(),
        )

    def build(self, row: RealitySceneRow) -> E.Built:
        try:
            return E.build(self.document(row))
        except E.EngineError as exc:  # a stored document that no longer builds
            raise ToolError("invalid_scene", str(exc), status=422) from exc

    # ---- create and update --------------------------------------------------------------------

    def create(
        self,
        req: TPL.GearTrainRequest,
        *,
        actor: str,
        conversation_id: str | None = None,
        reason: str = "created from a structured request",
    ) -> RealitySceneRow:
        if not _user(actor):
            raise ToolError(
                "forbidden",
                "only the user can create a scene (dimensions are never invented by an agent)",
                status=403,
            )
        try:
            doc, analyses = TPL.build_gear_train(req)
            built = E.build(doc)
        except (TPL.TemplateError, E.EngineError) as exc:
            raise ToolError("invalid_request", str(exc), status=422) from exc
        now = self._clock()
        an = [a.as_dict() for a in analyses]
        row = RealitySceneRow(
            id=str(uuid.uuid4()),
            name=doc.name,
            template=doc.template.id if doc.template else "custom",
            scene_version=doc.version,
            digest=doc.digest(),
            conversation_id=conversation_id,
            actor=actor,
            document=doc.model_dump(mode="json", by_alias=True),
            state=self._state(doc, an, built),
            created_at=now,
            updated_at=now,
        )
        with self.store.transaction() as uow:
            uow.reality.insert_scene(row)
            uow.reality.insert_version(self._version(row, actor, reason, {}))
        return row

    def update(
        self, scene_id: str, edits: builtins.list[dict[str, Any]], *, actor: str, reason: str
    ) -> tuple[RealitySceneRow, E.EditResult]:
        row = self.require(scene_id)
        if not _user(actor) and any(e.get("op") == "set_parameter" for e in edits):
            raise ToolError(
                "forbidden", "only the user can change a dimension or parameter", status=403
            )
        try:
            res = E.edit(self.document(row), edits)
            built = E.build(res.doc)
        except E.EngineError as exc:
            raise ToolError("invalid_edit", str(exc), status=422) from exc
        analyses = [a.as_dict() for a in res.analyses] or row.state.get("analyses", [])
        new = row.model_copy(
            update={
                "scene_version": res.doc.version,
                "digest": res.doc.digest(),
                "version": row.version + 1,
                "document": res.doc.model_dump(mode="json", by_alias=True),
                "state": self._state(res.doc, analyses, built),
                "updated_at": self._clock(),
            }
        )
        with self.store.transaction() as uow:
            if not uow.reality.update_scene(new, expected_version=row.version):
                raise ToolError("conflict", "the scene changed meanwhile; retry", status=409)
            uow.reality.insert_version(
                self._version(
                    new, actor, reason, {"components": res.changes, "summary": res.summary}
                )
            )
        return new, res

    # ---- derived views ------------------------------------------------------------------------

    def motion_state(self, scene_id: str, t: float) -> dict[str, Any]:
        doc = self.document(self.require(scene_id))
        res = K.resolve(doc)
        if not res.ok:
            raise ToolError("invalid_scene", "; ".join(res.errors), status=422)
        try:
            return K.state(doc, res, t)
        except ValueError as exc:
            raise ToolError("invalid_argument", str(exc), status=422) from exc

    def simulate(
        self, scene_id: str, solver: str, *, duration_s: float, steps: int
    ) -> dict[str, Any]:
        row = self.require(scene_id)
        result = SIM.run(
            solver,
            self.document(row),
            duration_s=duration_s,
            steps=steps,
            pair_analyses=row.state.get("analyses", []),
        )
        return result.as_dict()

    def inspect(self, scene_id: str, section: str) -> Any:
        row = self.require(scene_id)
        doc = row.document
        if section == "overview":
            return overview(row)
        if section == "document":
            return doc
        if section == "parameters":
            return doc.get("parameters", [])
        if section == "relationships":
            return {
                "joints": doc.get("joints", []),
                "couplings": doc.get("couplings", []),
                "drivers": doc.get("drivers", []),
                "pair_analyses": row.state.get("analyses", []),
                "motion_laws": row.state.get("build", {}).get("kinematics", {}),
            }
        if section == "components":
            mesh = row.state.get("build", {}).get("components", {})
            return [{**c, "build": mesh.get(c["id"])} for c in doc.get("components", [])]
        if section == "materials":
            return doc.get("materials", {})
        if section == "request":
            return row.state.get("request")
        if section == "versions":
            return [
                {
                    "scene_version": v.scene_version,
                    "digest": v.digest,
                    "actor": v.actor,
                    "reason": v.reason,
                    "changes": v.changes,
                    "created_at": v.created_at.isoformat(),
                }
                for v in self.versions(scene_id)
            ]
        if section == "solvers":
            return SIM.catalogue()
        raise ToolError("invalid_argument", f"unknown section {section}", status=422)


# ---- tool argument and output models ---------------------------------------------------------

_ID = Field(max_length=64)


class CreateArgs(Args):
    request: TPL.GearTrainRequest
    conversation_id: str | None = Field(default=None, max_length=64)
    reason: str = Field(default="created from a structured request", max_length=500)


class IdArgs(Args):
    scene_id: str = _ID


class Edit(Args):
    op: Literal["set_parameter", "set_material", "set_visible"]
    id: str | None = Field(default=None, max_length=48)
    component: str | None = Field(default=None, max_length=48)
    value: float | None = None
    material: str | None = Field(default=None, max_length=40)
    visible: bool | None = None


class UpdateArgs(Args):
    scene_id: str = _ID
    edits: list[Edit] = Field(min_length=1, max_length=20)
    reason: str = Field(min_length=1, max_length=500)


class StateArgs(Args):
    scene_id: str = _ID
    t: float = Field(default=0.0, ge=-1e7, le=1e7)


class SimulateArgs(Args):
    scene_id: str = _ID
    solver: str = Field(default="kinematics.gear_train", max_length=64)
    duration_s: float = Field(default=10.0, gt=0, le=3600)
    steps: int = Field(default=50, ge=1, le=500)


class InspectArgs(Args):
    scene_id: str = _ID
    section: Literal[
        "overview",
        "document",
        "parameters",
        "relationships",
        "components",
        "materials",
        "request",
        "versions",
        "solvers",
    ] = "overview"


class RealityOut(Out):
    scene_id: str
    scene_version: int
    overview: dict[str, Any]
    data: Any = None
    text: str = ""


def _svc(ctx: ToolContext) -> RealityService:
    svc: RealityService | None = ctx.reality
    if svc is None:
        raise ToolError("unavailable", "the reality engine is not configured", status=503)
    return svc


def _health(ctx: ToolContext) -> tuple[str, list[str]]:
    if ctx.reality is None:
        return "unavailable", ["the reality engine is not configured"]
    return "available", []


def _scopes(tool_id: str) -> Callable[[Any, ToolContext], list[tuple[str, str | None]]]:
    return lambda args, ctx: [(CAPABILITY, tool_id)]


def _sources(args: Any, out: Any) -> tuple[str, str, str | None, list[str]]:
    return ("tool", f"reality:{out.scene_id}", None, [getattr(out, "text", "")])


def _out(row: RealitySceneRow, head: str, data: Any = None) -> RealityOut:
    return RealityOut(
        scene_id=row.id,
        scene_version=row.scene_version,
        overview=overview(row),
        data=data,
        text=f"{head}: {row.name} (version {row.scene_version})",
    )


async def _create(a: CreateArgs, ctx: ToolContext) -> RealityOut:
    row = _svc(ctx).create(
        a.request, actor=ctx.actor, conversation_id=a.conversation_id, reason=a.reason
    )
    return _out(
        row,
        "Scene created",
        {"explanation": row.state["explanation"], "analyses": row.state["analyses"]},
    )


async def _get(a: IdArgs, ctx: ToolContext) -> RealityOut:
    row = _svc(ctx).require(a.scene_id)
    return _out(row, "Scene", {"document": row.document})


async def _update(a: UpdateArgs, ctx: ToolContext) -> RealityOut:
    edits = [e.model_dump(exclude_none=True) for e in a.edits]
    row, res = _svc(ctx).update(a.scene_id, edits, actor=ctx.actor, reason=a.reason)
    return _out(
        row,
        "Scene updated",
        {"changes": res.changes, "summary": res.summary, "analyses": row.state["analyses"]},
    )


async def _state(a: StateArgs, ctx: ToolContext) -> RealityOut:
    svc = _svc(ctx)
    st = svc.motion_state(a.scene_id, a.t)
    return _out(svc.require(a.scene_id), f"State at t = {a.t:g} s", st)


async def _simulate(a: SimulateArgs, ctx: ToolContext) -> RealityOut:
    svc = _svc(ctx)
    res = svc.simulate(a.scene_id, a.solver, duration_s=a.duration_s, steps=a.steps)
    head = f"Solver {a.solver}: " + ("completed" if res["ok"] else "not run")
    return _out(svc.require(a.scene_id), head, res)


async def _inspect(a: InspectArgs, ctx: ToolContext) -> RealityOut:
    svc = _svc(ctx)
    return _out(svc.require(a.scene_id), f"Section {a.section}", svc.inspect(a.scene_id, a.section))


def reality_tools() -> list[Tool]:
    defs: list[tuple[str, str, str, type[Args], Handler, str]] = [
        (
            CREATE,
            "Reality Create",
            "Create a scene from a validated gear-train request (tooth counts and module are "
            "required; other values get stated defaults). Meshing is validated before the scene "
            "is accepted.",
            CreateArgs,
            _create,
            "compute",
        ),
        (GET, "Reality Get", "Read a scene document.", IdArgs, _get, "none"),
        (
            UPDATE,
            "Reality Update",
            "Apply typed edits (set_parameter, set_material, set_visible) as a new version; "
            "dependent geometry is regenerated and meshing re-validated. Parameters are "
            "user-only.",
            UpdateArgs,
            _update,
            "compute",
        ),
        (
            STATE,
            "Reality State",
            "Joint coordinates and component poses at time t from the deterministic motion laws.",
            StateArgs,
            _state,
            "none",
        ),
        (
            SIMULATE,
            "Reality Simulate",
            "Run a registered solver. Only kinematics.gear_train is implemented; every other "
            "domain reports that it is not implemented and computes nothing.",
            SimulateArgs,
            _simulate,
            "compute",
        ),
        (
            INSPECT,
            "Reality Inspect",
            "Read one section of a scene (parameters, relationships, components, materials, "
            "request, versions, solvers).",
            InspectArgs,
            _inspect,
            "none",
        ),
    ]
    tools: list[Tool] = []
    for tid, name, desc, a_model, handler, side in defs:
        d = define(
            id=tid,
            name=name,
            description=desc,
            category="reality",
            input_model=a_model,
            output_model=RealityOut,
            capabilities=(CAPABILITY,),
            risk=0,
            side_effect=side,
            status="partial" if tid == SIMULATE else "implemented",
            note="One solver implemented (gear-train kinematics)." if tid == SIMULATE else "",
            timeout_s=30.0,
            limits=Limits(max_input_bytes=100_000, max_output_bytes=400_000),
            idempotent=side == "none",
            documentation=desc + " " + NOTE,
        )
        tools.append(Tool(d, a_model, RealityOut, handler, _scopes(tid), _sources, _health))
    return tools


__all__ = ["CAPABILITY", "RealityService", "overview", "reality_tools"]
