"""Geometry tools (Day 21): ``geometry.create``, ``geometry.update``, ``geometry.check``,
``geometry.export``, ``geometry.inspect``, ``geometry.status``, ``geometry.sync`` and
``geometry.report``.

The engine (``vector.geometry``) is a pure library. This service stores geometry models
(``geometry_project``) and every specification version (``geometry_version``, append-only),
links each model to the design it came from (design id, design specification version,
configuration, concept id) and records the design values it bound, so that a design change is
detected (``geometry.status``) and applied only by an explicit ``geometry.sync``.

The optional volume cross-check is a separate tool call (``science.evaluate_model``) through the
tool service as the same actor, so Guardian decides it and it has its own audit record.

Limits: the specification limits of ``vector.geometry.spec`` (parts, assemblies, mates, rules,
depth, extents), the mesh limits of ``vector.geometry.export`` (triangles, buffer bytes), at
most ``MAX_CALLS`` nested calls per tool call, bounded outputs. The glTF document is never
written to a file: it is returned (when small) or served by the REST API, regenerated from the
stored specification and matched against the SHA-256 recorded by the Guardian-checked export.

All tools need the R0 capability ``geometry.analysis``. Only the user can enter or change a
dimension value; agents can draft geometry from a design (whose values are bound with their
provenance), place parts, run checks, export, inspect and synchronise, never invent a size.
"""

from __future__ import annotations

import asyncio
import builtins
import json
import re
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import Field, model_validator

from vector.geometry import TOOL_IDS
from vector.geometry import assembly as g_asm
from vector.geometry import checks as g_checks
from vector.geometry import convert as g_convert
from vector.geometry import export as g_export
from vector.geometry import project as g_project
from vector.geometry import report as g_report
from vector.geometry import shapes as g_shapes
from vector.geometry.spec import GeometrySpec
from vector.memory.models import SourceRef, strictest
from vector.persistence.models import GeometryProjectRow, GeometryVersionRow
from vector.persistence.ports import Store
from vector.tools.base import Args, Handler, Out, Tool, ToolContext, define
from vector.tools.geometry_cad import cad_tools
from vector.tools.models import Limits, ToolError

(CREATE, UPDATE, CHECK, EXPORT, INSPECT, STATUS, SYNC, REPORT) = TOOL_IDS
CAPABILITY = "geometry.analysis"
EVALUATE = "science.evaluate_model"
MAX_CALLS = 8  # nested tool calls one geometry tool call may make
MAX_CASES = 50  # science.evaluate_model cases per call
INLINE_DOCUMENT_BYTES = 300_000  # larger glTF documents are served by the REST API only
NOT_MANUFACTURING = (
    "A geometric model of idealised primitives, not a CAD or manufacturing model: nothing has "
    "been built or measured, and passing the checks is not manufacturability."
)
SECTIONS = (
    "overview",
    "spec",
    "checks",
    "model",
    "missing",
    "export",
    "volume_check",
    "staleness",
    "bound",
    "links",
    "versions",
    "lifecycle",
)
_VOLUME = {  # independent expressions of each primitive's volume (SI)
    "box": "x*y*z",
    "hollow_box": "x*y*z - (x - 2*w)*(y - 2*w)*(z - 2*w)",
    "cylinder": "pi*r^2*h",
    "sphere": "4/3*pi*r^3",
    "cone": "pi*h/3*(r^2 + r*t + t^2)",
    "prism": "A*h",
}
_VARS = {"x": "x", "y": "y", "z": "z", "wall": "w", "radius": "r", "height": "h", "top_radius": "t"}
_CASE = re.compile(r"[^A-Za-z0-9_]")


def _bounded(data: Any, limit: int = 150_000) -> Any:
    text = json.dumps(data, ensure_ascii=False, default=str)
    if len(text) <= limit:
        return data
    return {"truncated": True, "size": len(text), "preview": text[:limit]}


def _user(actor: str) -> bool:
    return actor.startswith("user:")


def dimension_values(spec: dict[str, Any]) -> dict[str, str]:
    """``part.dimension`` -> its value, unit, origin, source and parameter, for every
    dimension that has a value."""
    out: dict[str, str] = {}
    for p in spec.get("parts", []):
        for name, d in p.get("dims", {}).items():
            if isinstance(d, dict) and d.get("value") is not None:
                key = [d.get(k) for k in ("value", "unit", "origin", "source", "parameter")]
                out[f"{p['id']}.{name}"] = json.dumps(key, sort_keys=True, default=str)
    return out


def _forbid_new_values(old: dict[str, Any] | None, new: dict[str, Any], actor: str) -> None:
    """Agents never enter or change a dimension value (only the user, or ``geometry.sync``
    from the design, can)."""
    if _user(actor):
        return
    before = dimension_values(old) if old else {}
    changed = sorted(k for k, v in dimension_values(new).items() if before.get(k) != v)
    if changed:
        raise ToolError(
            "user_decision_required",
            "only the user can enter or change a dimension value (agents bind dimensions to "
            "design parameters or leave them unknown): " + ", ".join(changed[:10]),
            status=403,
        )


class GeometryService:
    """Stores geometry models and runs their checks. ``tools`` is set once the tool service
    exists (the service and the tools refer to each other)."""

    def __init__(
        self,
        store: Store,
        *,
        tools: Any = None,
        memory: Any = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.store = store
        self.tools = tools  # vector.tools.service.ToolService
        self.memory = memory  # vector.memory.MemoryService (optional)
        self._clock = clock or (lambda: datetime.now(UTC))

    def available(self) -> set[str]:
        if self.tools is None:
            return set()
        return {
            h["tool_id"]
            for h in self.tools.health()
            if h["operational"] and h["tool_id"] == EVALUATE
        }

    # ---- storage ----------------------------------------------------------------------------

    def get(self, geometry_id: str) -> GeometryProjectRow | None:
        with self.store.read() as uow:
            return uow.geometry.get_project(geometry_id)

    def require(self, geometry_id: str) -> GeometryProjectRow:
        row = self.get(geometry_id)
        if row is None:
            raise ToolError("not_found", "geometry model not found", status=404)
        return row

    def list(
        self, *, design_id: str | None = None, limit: int = 50, offset: int = 0
    ) -> builtins.list[GeometryProjectRow]:
        with self.store.read() as uow:
            return list(uow.geometry.projects(design_id=design_id, limit=limit, offset=offset))

    def versions(self, geometry_id: str) -> builtins.list[GeometryVersionRow]:
        self.require(geometry_id)
        with self.store.read() as uow:
            return list(uow.geometry.versions(geometry_id))

    def delete(self, geometry_id: str, *, actor: str) -> None:
        if not _user(actor):
            raise ToolError("forbidden", "only the user can delete a geometry model", status=403)
        with self.store.transaction() as uow:
            if not uow.geometry.delete_project(geometry_id):
                raise ToolError("not_found", "geometry model not found", status=404)

    def _now(self) -> str:
        return self._clock().isoformat()

    def _version_row(self, geometry_id: str, state: dict[str, Any]) -> GeometryVersionRow:
        v = state["versions"][-1]
        return GeometryVersionRow(
            id=str(uuid.uuid4()),
            geometry_id=geometry_id,
            spec_version=state["version"],
            spec_digest=v["digest"],
            actor=v["actor"],
            reason=v["reason"][:1000],
            spec=state["spec"],
            created_at=self._clock(),
        )

    def _save(
        self, row: GeometryProjectRow, state: dict[str, Any], *, new_version: bool = False
    ) -> GeometryProjectRow:
        new = row.model_copy(
            update={
                "state": state,
                "status": state["status"],
                "version": row.version + 1,
                "spec_version": state["version"],
                "spec_digest": g_convert.digest(state["spec"]),
                "design_version": state["links"].get("design_version"),
                "name": state["spec"]["title"][:200],
                "updated_at": self._clock(),
            }
        )
        with self.store.transaction() as uow:
            if not uow.geometry.update_project(new, expected_version=row.version):
                raise ToolError("conflict", "the geometry changed meanwhile; retry", status=409)
            if new_version:
                uow.geometry.insert_version(self._version_row(row.id, state))
        return new

    def _design(self, design_id: str) -> Any:
        with self.store.read() as uow:
            d = uow.design.get_project(design_id)
        if d is None:
            raise ToolError("not_found", "design not found", status=404)
        return d

    # ---- create, update, sync ---------------------------------------------------------------

    def create(
        self,
        *,
        design_id: str | None,
        configuration: str | None,
        bindings: dict[str, Any] | None,
        spec: GeometrySpec | None,
        actor: str,
        execution_id: str | None,
    ) -> GeometryProjectRow:
        notes: builtins.list[str] = []
        bound: dict[str, Any] = {}
        links: dict[str, Any] = {
            "design_id": None,
            "design_version": None,
            "configuration": None,
            "concept_id": None,
        }
        if spec is not None:
            data = spec.model_dump(mode="json", by_alias=True)
            _forbid_new_values(None, data, actor)
            reason = "structured geometry specification supplied"
            links["concept_id"] = data.get("concept_id")
            if data.get("design_id"):
                d = self._design(data["design_id"])
                links.update(
                    design_id=d.id,
                    design_version=data.get("design_version"),
                    configuration=data.get("configuration"),
                    concept_id=data.get("concept_id") or d.concept_id,
                )
                try:
                    params, _ = g_convert.parameter_values(d.state, data.get("configuration"))
                except KeyError:
                    params = g_convert.parameter_values(d.state, None)[0]
                bound = g_convert.bound_values(params, data)
        else:
            if not design_id:
                raise ToolError("invalid_arguments", "give a design_id or a spec", status=422)
            if not _user(actor) and any(
                isinstance(v, dict) and v.get("value") is not None
                for b in (bindings or {}).values()
                for v in (b.get("dims") or {}).values()
            ):
                raise ToolError(
                    "user_decision_required",
                    "agents bind dimensions to design parameters by name; only the user can "
                    "enter a dimension value",
                    status=403,
                )
            d = self._design(design_id)
            try:
                data, notes, bound = g_convert.draft(
                    design_id, d.state, configuration=configuration, bindings=bindings
                )
            except KeyError as exc:
                raise ToolError(
                    "not_found",
                    f"no configuration {configuration} in design version {d.state['version']}",
                    status=404,
                ) from exc
            links.update(
                design_id=design_id,
                design_version=d.state["version"],
                configuration=configuration,
                concept_id=d.concept_id,
            )
            reason = f"drafted from design {design_id} v{d.state['version']}" + (
                f" configuration {configuration}" if configuration else " (base values)"
            )
        try:
            state = g_project.new(
                data, actor=actor, at=self._now(), reason=reason, links=links, bound=bound
            )
        except ValueError as exc:
            raise ToolError("invalid_spec", str(exc)[:1000], status=422) from exc
        state["draft_notes"] = notes
        now = self._clock()
        row = GeometryProjectRow(
            id=str(uuid.uuid4()),
            name=state["spec"]["title"][:200],
            status=state["status"],
            design_id=links["design_id"],
            design_version=links["design_version"],
            concept_id=links["concept_id"],
            spec_version=1,
            spec_digest=g_convert.digest(state["spec"]),
            execution_id=execution_id,
            actor=actor,
            state=state,
            created_at=now,
            updated_at=now,
        )
        with self.store.transaction() as uow:
            uow.geometry.insert_project(row)
            uow.geometry.insert_version(self._version_row(row.id, state))
        return row

    def update(
        self, geometry_id: str, changes: dict[str, Any], *, actor: str, reason: str
    ) -> tuple[GeometryProjectRow, dict[str, Any]]:
        """A new specification version (never an overwrite)."""
        row = self.require(geometry_id)
        state = json.loads(json.dumps(row.state))
        try:
            new_spec = g_project.apply_changes(state["spec"], changes)
        except (ValueError, KeyError, TypeError) as exc:
            raise ToolError("invalid_spec", str(exc)[:1000], status=422) from exc
        _forbid_new_values(state["spec"], new_spec, actor)
        try:
            diff = g_project.revise(state, new_spec, actor=actor, at=self._now(), reason=reason)
        except ValueError as exc:
            raise ToolError("invalid_spec", str(exc)[:1000], status=422) from exc
        if state["links"].get("design_id"):  # bound values now in the spec
            d = self.get_design_state(state["links"]["design_id"])
            if d is not None:
                state["bound"] = {
                    **g_convert.bound_values(
                        self._params(d, state["links"].get("configuration")), state["spec"]
                    ),
                    **{k: v for k, v in state.get("bound", {}).items()},
                }
        return self._save(row, state, new_version=True), diff

    def get_design_state(self, design_id: str) -> dict[str, Any] | None:
        with self.store.read() as uow:
            d = uow.design.get_project(design_id)
        return None if d is None else d.state

    @staticmethod
    def _params(design: dict[str, Any], configuration: str | None) -> dict[str, Any]:
        try:
            return g_convert.parameter_values(design, configuration)[0]
        except KeyError:
            return g_convert.parameter_values(design, None)[0]

    def status(self, geometry_id: str) -> dict[str, Any]:
        row = self.require(geometry_id)
        design_id = row.state["links"].get("design_id")
        design = self.get_design_state(design_id) if design_id else None
        return {
            "geometry_id": row.id,
            "spec_version": row.state["version"],
            **g_project.staleness(row.state, design),
        }

    def sync(
        self, geometry_id: str, *, actor: str, configuration: str | None, keep_configuration: bool
    ) -> tuple[GeometryProjectRow, dict[str, Any]]:
        """Explicit regeneration from the current design: a new geometry version."""
        row = self.require(geometry_id)
        state = json.loads(json.dumps(row.state))
        links = state["links"]
        if not links.get("design_id"):
            raise ToolError("invalid_state", "this geometry is not linked to a design", status=409)
        design = self.get_design_state(links["design_id"])
        if design is None:
            raise ToolError("not_found", "the linked design no longer exists", status=404)
        cfg = links.get("configuration") if keep_configuration else configuration
        if cfg is not None and not any(c["id"] == cfg for c in design.get("configurations") or []):
            raise ToolError(
                "configuration_unavailable",
                f"configuration {cfg} is not in design version {design['version']} (design "
                "configurations are regenerated for every design version): give one of its "
                "current configurations, or keep_configuration=false for the base values",
                status=409,
            )
        before = g_project.staleness(state, design)
        spec, rep = g_project.sync(state, links["design_id"], design, configuration=cfg)
        if (
            g_convert.digest(spec) == g_convert.digest(state["spec"])
            and design["version"] == links.get("design_version")
            and cfg == links.get("configuration")
        ):
            raise ToolError("invalid_state", "the geometry is already current", status=409)
        state["links"].update(design_version=design["version"], configuration=cfg)
        try:
            g_project.revise(
                state,
                spec,
                actor=actor,
                at=self._now(),
                reason=f"synchronised with design v{design['version']}"
                + (f" configuration {cfg}" if cfg else " (base values)"),
                extra={
                    "synced_from": {
                        "design_version": before.get("design_version_linked"),
                        "to": design["version"],
                        "configuration": cfg,
                    }
                },
            )
        except ValueError as exc:
            raise ToolError("invalid_spec", str(exc)[:1000], status=422) from exc
        state["bound"] = rep["bound"]
        state["last_sync"] = {
            **{k: v for k, v in rep.items() if k != "bound"},
            "staleness_before": before,
            "at": self._now(),
        }
        return self._save(row, state, new_version=True), state["last_sync"]

    # ---- checks and export ------------------------------------------------------------------

    def _resolved(self, state: dict[str, Any]) -> dict[str, Any]:
        return g_asm.resolve(state["spec"])

    async def check(
        self,
        geometry_id: str,
        *,
        actor: str,
        execution_id: str | None,
        volume_check: bool,
        cancel: asyncio.Event | None,
    ) -> GeometryProjectRow:
        row = self.require(geometry_id)
        state = json.loads(json.dumps(row.state))
        r = self._resolved(state)
        state["checks"] = g_checks.check(state["spec"], r)
        if volume_check:
            state["volume_check"] = await self._volume_check(
                geometry_id, r, actor=actor, execution_id=execution_id, cancel=cancel
            )
        if state["checks"]["valid"]:
            g_project.advance(
                state,
                "checked",
                actor=actor,
                at=self._now(),
                reason=f"checks: {state['checks']['verdict']}",
            )
        return self._save(row, state)

    async def _volume_check(
        self,
        geometry_id: str,
        r: dict[str, Any],
        *,
        actor: str,
        execution_id: str | None,
        cancel: asyncio.Event | None,
    ) -> dict[str, Any]:
        """Re-compute every drawn primitive's volume with ``science.evaluate_model`` from its
        dimensions (one call per primitive kind) and compare with the engine's values."""
        if self.tools is None or EVALUATE not in self.available():
            return {"status": "not_run", "reason": f"{EVALUATE} is not available here"}
        if not r["shapes"]:
            return {"status": "not_run", "reason": "no part has complete dimensions"}
        by_kind: dict[str, builtins.list[tuple[str, dict[str, float]]]] = {}
        local: dict[str, float] = {}
        for pid, s in r["shapes"].items():
            vals = {_VARS[k]: v for k, v in s.d.items() if k in _VARS}
            if s.kind == "prism":
                vals = {"A": abs(g_shapes.area(s.polygon)), "h": s.d["height"]}
            elif s.kind == "cone":
                vals.setdefault("t", 0.0)
            by_kind.setdefault(s.kind, []).append((pid, vals))
            local[pid] = g_shapes.volume(s)
        calls: builtins.list[dict[str, Any]] = []
        rows: builtins.list[dict[str, Any]] = []
        budget = MAX_CALLS
        skipped: builtins.list[str] = []
        for kind, items in sorted(by_kind.items()):
            for i in range(0, len(items), MAX_CASES):
                chunk = items[i : i + MAX_CASES]
                if cancel is not None and cancel.is_set():
                    raise ToolError("cancelled", "the geometry check was cancelled", status=409)
                if budget <= 0:
                    skipped += [pid for pid, _ in chunk]
                    continue
                budget -= 1
                ids = {_CASE.sub("_", pid): pid for pid, _ in chunk}
                args = {
                    "definitions": [{"name": "V", "expression": _VOLUME[kind]}],
                    "cases": [
                        {"id": cid, "values": dict(chunk[n][1])} for n, cid in enumerate(ids)
                    ],
                }
                rec = await self.tools.submit(
                    EVALUATE,
                    args,
                    actor=actor,
                    within=execution_id,
                    origin={"geometry": geometry_id, "step": "volume_check", "kind": kind},
                )
                calls.append({"execution_id": rec.id, "status": rec.status, "kind": kind})
                result = ((rec.result or {}).get("output") or {}).get("result") or {}
                got = {c["id"]: (c.get("values") or {}).get("V") for c in result.get("cases", [])}
                for cid, pid in ids.items():
                    v = got.get(cid)
                    diff = (
                        abs(v - local[pid]) / max(abs(local[pid]), 1e-30)
                        if isinstance(v, (int, float))
                        else None
                    )
                    rows.append(
                        {
                            "part": pid,
                            "kind": kind,
                            "engine_m3": local[pid],
                            "independent_m3": v,
                            "relative_difference": diff,
                        }
                    )
        diffs: builtins.list[float] = [
            float(x["relative_difference"]) for x in rows if x["relative_difference"] is not None
        ]
        agree = bool(diffs) and len(diffs) == len(rows) and max(diffs) <= 1e-9 and not skipped
        return {
            "tool": EVALUATE,
            "status": "agrees"
            if agree
            else ("disagrees" if diffs and max(diffs) > 1e-9 else "incomplete"),
            "execution_id": calls[0]["execution_id"] if calls else None,
            "calls": calls,
            "parts": rows,
            "skipped": skipped,
            "max_relative_difference": max(diffs) if diffs else None,
            "note": "an independent evaluation of the closed-form volume of each idealised "
            "primitive from its dimensions; it checks the arithmetic, not the geometry's realism",
        }

    def render(self, state: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        r = self._resolved(state)
        meta = {
            "geometry_spec_version": state["version"],
            "design_id": state["links"].get("design_id"),
            "design_version": state["links"].get("design_version"),
            "configuration": state["links"].get("configuration"),
            "concept_id": state["links"].get("concept_id"),
        }
        try:
            return g_export.gltf(state["spec"], r, meta=meta)
        except ValueError as exc:
            raise ToolError("limit_exceeded", str(exc)[:1000], status=413) from exc

    def export(self, geometry_id: str, *, actor: str) -> tuple[GeometryProjectRow, dict[str, Any]]:
        row = self.require(geometry_id)
        state = json.loads(json.dumps(row.state))
        doc, summary = self.render(state)
        summary["spec_version"] = state["version"]
        summary["at"] = self._now()
        state["export"] = summary
        if state["status"] == "checked":
            g_project.advance(
                state,
                "exported",
                actor=actor,
                at=self._now(),
                reason=f"glTF export {summary['sha256'][:12]}",
            )
        return self._save(row, state), doc

    def document(self, geometry_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
        """The glTF document of the last authorised export, regenerated from the stored
        specification and verified against its recorded SHA-256."""
        row = self.require(geometry_id)
        ex = row.state.get("export")
        if not ex:
            raise ToolError("not_exported", "run geometry.export first", status=409)
        doc, summary = self.render(row.state)
        if summary["sha256"] != ex["sha256"]:
            raise ToolError(
                "stale_export", "the export no longer matches; export again", status=409
            )
        return doc, summary

    def report(self, geometry_id: str) -> dict[str, Any]:
        row = self.require(geometry_id)
        state = dict(row.state)
        state["staleness"] = self.status(geometry_id)
        return {
            "geometry_id": row.id,
            "sections": list(g_report.TITLES),
            "markdown": g_report.markdown(state),
        }

    def inspect(self, geometry_id: str, section: str) -> Any:
        row = self.require(geometry_id)
        st = row.state
        if section == "overview":
            return overview(row)
        if section == "model":
            return g_export.model(st["spec"], self._resolved(st))
        if section == "missing":
            r = self._resolved(st)
            return g_checks.check(st["spec"], r)["missing_dimensions"]
        if section == "staleness":
            return self.status(geometry_id)
        if section == "versions":
            return [
                {
                    "spec_version": v.spec_version,
                    "digest": v.spec_digest,
                    "actor": v.actor,
                    "reason": v.reason,
                    "at": v.created_at.isoformat(),
                }
                for v in self.versions(row.id)
            ]
        return st.get(section)

    def remember(self, geometry_id: str, *, project_id: str, actor: str) -> dict[str, Any]:
        """Reference a geometry model from a project's memory (user only)."""
        if not _user(actor):
            raise ToolError("forbidden", "only the user can add geometry memories", status=403)
        if self.memory is None:
            raise ToolError("unavailable", "the memory engine is not configured", status=503)
        row = self.require(geometry_id)
        with self.store.read() as uow:
            project = uow.projects.get(project_id)
        if project is None:
            raise ToolError("not_found", "project not found", status=404)
        o = overview(row)
        rep = self.memory.observe_engineering(
            SourceRef(
                source_kind="engineering",
                project_id=project_id,
                privacy=strictest("personal", str(project.metadata.get("privacy", "personal"))),
            ),
            name=f"geometry: {row.name}"[:200],
            refs={
                "geometry_model": row.id,
                "geometry_version": str(row.state["version"]),
                "spec_digest": row.spec_digest,
                **({"design_project": row.design_id} if row.design_id else {}),
                **({"concept_project": row.concept_id} if row.concept_id else {}),
            },
            summary=(
                f"geometry v{o['spec_version']} ({o['status']}); {o['parts']} parts, "
                f"{o['missing_dimensions']} missing dimension(s); verdict "
                f"{o['verdict'] or 'not checked'}"
            )[:1000],
        )
        return {"geometry_id": row.id, "project_id": project_id, **rep.as_dict()}


def overview(row: GeometryProjectRow) -> dict[str, Any]:
    st = row.state
    ch = st.get("checks") or {}
    parts = st["spec"]["parts"]
    return {
        "geometry_id": row.id,
        "title": st["spec"]["title"],
        "status": row.status,
        "spec_version": st["version"],
        "design_id": st["links"].get("design_id"),
        "design_version": st["links"].get("design_version"),
        "configuration": st["links"].get("configuration"),
        "concept_id": st["links"].get("concept_id"),
        "parts": len(parts),
        "assemblies": len(st["spec"]["assemblies"]),
        "missing_dimensions": sum(
            1 for p in parts for d in p["dims"].values() if d.get("value") is None
        ),
        "verdict": ch.get("verdict"),
        "interference": len(ch.get("interference", [])) if ch else None,
        "export_sha256": (st.get("export") or {}).get("sha256"),
    }


def _text(row: GeometryProjectRow, head: str) -> str:
    o = overview(row)
    return (
        f"{head}: geometry {row.id} v{o['spec_version']} ({o['status']}); {o['parts']} part(s), "
        f"{o['missing_dimensions']} missing dimension(s); verdict {o['verdict'] or 'not checked'}."
        f" {NOT_MANUFACTURING}"
    )[:3000]


# ---- tool argument and output models ---------------------------------------------------------

_ID = Field(max_length=64)


class Binding(Args):
    kind: Literal["box", "hollow_box", "cylinder", "sphere", "cone", "extrusion"] | None = None
    role: Literal["component", "envelope", "external"] | None = None
    dims: dict[str, str | dict[str, Any]] = Field(default_factory=dict, max_length=8)


class CreateArgs(Args):
    design_id: str | None = Field(default=None, max_length=64)
    configuration: str | None = Field(default=None, max_length=32)
    bindings: dict[str, Binding] | None = Field(default=None, max_length=120)
    spec: GeometrySpec | None = None

    @model_validator(mode="after")
    def _one(self) -> CreateArgs:
        if (self.spec is None) == (self.design_id is None):
            raise ValueError("give design_id (with optional configuration and bindings) or a spec")
        return self


class GeometryOut(Out):
    geometry_id: str
    status: str
    spec_version: int
    overview: dict[str, Any]
    data: Any = None
    text: str = ""


class UpdateArgs(Args):
    geometry_id: str = _ID
    changes: dict[str, Any] = Field(max_length=10)
    reason: str = Field(min_length=1, max_length=500)


class CheckArgs(Args):
    geometry_id: str = _ID
    volume_check: bool = False


class ExportArgs(Args):
    geometry_id: str = _ID
    format: Literal["gltf"] = "gltf"
    include_document: bool = False


class IdArgs(Args):
    geometry_id: str = _ID


class SyncArgs(Args):
    geometry_id: str = _ID
    keep_configuration: bool = True
    configuration: str | None = Field(default=None, max_length=32)


class InspectArgs(Args):
    geometry_id: str = _ID
    section: Literal[
        "overview",
        "spec",
        "checks",
        "model",
        "missing",
        "export",
        "volume_check",
        "staleness",
        "bound",
        "links",
        "versions",
        "lifecycle",
    ] = "overview"


class ReportArgs(Args):
    geometry_id: str = _ID
    format: Literal["markdown", "json"] = "markdown"


def _svc(ctx: ToolContext) -> GeometryService:
    svc: GeometryService | None = ctx.geometry
    if svc is None:
        raise ToolError("unavailable", "the geometry engine is not configured", status=503)
    return svc


def _health(ctx: ToolContext) -> tuple[str, list[str]]:
    if ctx.geometry is None:
        return "unavailable", ["the geometry engine is not configured"]
    return "available", []


def _scopes(tool_id: str) -> Callable[[Any, ToolContext], list[tuple[str, str | None]]]:
    return lambda args, ctx: [(CAPABILITY, tool_id)]


def _sources(args: Any, out: Any) -> tuple[str, str, str | None, list[str]]:
    return ("tool", f"geometry:{out.geometry_id}", None, [getattr(out, "text", "")])


def _out(row: GeometryProjectRow, head: str, data: Any = None) -> GeometryOut:
    return GeometryOut(
        geometry_id=row.id,
        status=row.status,
        spec_version=row.state["version"],
        overview=overview(row),
        data=_bounded(data),
        text=_text(row, head),
    )


async def _create(a: CreateArgs, ctx: ToolContext) -> GeometryOut:
    row = _svc(ctx).create(
        design_id=a.design_id,
        configuration=a.configuration,
        bindings={k: v.model_dump(exclude_none=True) for k, v in (a.bindings or {}).items()},
        spec=a.spec,
        actor=ctx.actor,
        execution_id=ctx.execution_id or None,
    )
    st = row.state
    return _out(
        row,
        "Geometry created",
        {"spec": st["spec"], "notes": st.get("draft_notes"), "bound": st["bound"]},
    )


async def _update(a: UpdateArgs, ctx: ToolContext) -> GeometryOut:
    row, diff = _svc(ctx).update(a.geometry_id, a.changes, actor=ctx.actor, reason=a.reason)
    return _out(row, f"Geometry version {row.state['version']} created", {"diff": diff})


async def _check(a: CheckArgs, ctx: ToolContext) -> GeometryOut:
    row = await _svc(ctx).check(
        a.geometry_id,
        actor=ctx.actor,
        execution_id=ctx.execution_id or None,
        volume_check=a.volume_check,
        cancel=ctx.cancel,
    )
    return _out(
        row,
        "Geometry checked",
        {"checks": row.state["checks"], "volume_check": row.state.get("volume_check")},
    )


async def _export(a: ExportArgs, ctx: ToolContext) -> GeometryOut:
    row, doc = _svc(ctx).export(a.geometry_id, actor=ctx.actor)
    summary = row.state["export"]
    data: dict[str, Any] = {"summary": summary}
    if a.include_document:
        if summary["document_bytes"] <= INLINE_DOCUMENT_BYTES:
            data["document"] = doc
        else:
            data["document_note"] = (
                f"{summary['document_bytes']} bytes: larger than {INLINE_DOCUMENT_BYTES}; "
                "download it from the REST API (GET /api/v1/geometry/models/{id}/export.gltf)"
            )
    return _out(row, f"glTF export ({summary['triangles']} triangles)", _bounded(data, 350_000))


async def _inspect(a: InspectArgs, ctx: ToolContext) -> GeometryOut:
    svc = _svc(ctx)
    data = svc.inspect(a.geometry_id, a.section)
    return _out(svc.require(a.geometry_id), f"Section {a.section}", data)


async def _status(a: IdArgs, ctx: ToolContext) -> GeometryOut:
    svc = _svc(ctx)
    st = svc.status(a.geometry_id)
    return _out(svc.require(a.geometry_id), f"Design link: {st['status']}", st)


async def _sync(a: SyncArgs, ctx: ToolContext) -> GeometryOut:
    row, rep = _svc(ctx).sync(
        a.geometry_id,
        actor=ctx.actor,
        configuration=a.configuration,
        keep_configuration=a.keep_configuration and a.configuration is None,
    )
    return _out(row, f"Geometry synchronised (version {row.state['version']})", rep)


async def _report(a: ReportArgs, ctx: ToolContext) -> GeometryOut:
    svc = _svc(ctx)
    rep = svc.report(a.geometry_id)
    row = svc.require(a.geometry_id)
    data = {"markdown": rep["markdown"]} if a.format == "markdown" else rep
    return _out(row, f"Geometry report ({len(rep['sections'])} sections)", _bounded(data, 350_000))


_DOC = (
    " Dimensions are bound to design parameters with their provenance or stay unknown (never "
    "invented); interference results state the method (exact, certified bounds, or bounding "
    "boxes only); exports are visualisations, not CAD or manufacturing models."
)


def geometry_tools() -> list[Tool]:
    defs: list[tuple[str, str, str, type[Args], Handler, str, float]] = [
        (
            CREATE,
            "Geometry Create",
            "Create a geometry model from a design (one part per component, keeping its id; "
            "dimensions bound to design parameters, unknown otherwise; one sub-assembly per "
            "subsystem) or from a geometry.spec.v0 specification.",
            CreateArgs,
            _create,
            "compute",
            30.0,
        ),
        (
            UPDATE,
            "Geometry Update",
            "Change the geometry (placements, mates, rules, parts, assemblies; dimension values "
            "are user-only) as a new version; earlier versions are kept.",
            UpdateArgs,
            _update,
            "compute",
            30.0,
        ),
        (
            CHECK,
            "Geometry Check",
            "Validate and resolve the assembly; report missing geometry, interference "
            "(bounding boxes vs. exact or certified results), clearance and containment rules; "
            "optionally re-compute volumes through science.evaluate_model.",
            CheckArgs,
            _check,
            "compute",
            120.0,
        ),
        (
            EXPORT,
            "Geometry Export",
            "Export a bounded glTF 2.0 visualisation (hierarchy, stable ids, provenance in "
            "extras; Y up, metres). Not CAD, not STEP.",
            ExportArgs,
            _export,
            "compute",
            120.0,
        ),
        (
            INSPECT,
            "Geometry Inspect",
            "Read one section of a geometry model.",
            InspectArgs,
            _inspect,
            "none",
            30.0,
        ),
        (
            STATUS,
            "Geometry Status",
            "Whether the source design changed since the geometry was drawn from it (stale), and "
            "which bound parameters changed. Never updates the geometry.",
            IdArgs,
            _status,
            "none",
            20.0,
        ),
        (
            SYNC,
            "Geometry Sync",
            "Explicitly regenerate the geometry's bound dimensions from the current design as a "
            "new version (placements, mates and rules are kept).",
            SyncArgs,
            _sync,
            "compute",
            30.0,
        ),
        (
            REPORT,
            "Geometry Report",
            "The traceable geometry report (14 sections).",
            ReportArgs,
            _report,
            "none",
            30.0,
        ),
    ]
    tools: list[Tool] = []
    for tid, name, desc, a_model, handler, side, timeout in defs:
        d = define(
            id=tid,
            name=name,
            description=desc,
            category="geometry",
            input_model=a_model,
            output_model=GeometryOut,
            capabilities=(CAPABILITY,),
            risk=0,
            side_effect=side,
            status="partial" if tid in (CHECK, EXPORT) else "implemented",
            note={
                CHECK: "Exact for box pairs; certified distance bounds otherwise; no CAD kernel.",
                EXPORT: "glTF visualisation only; STEP and other CAD exchange are not produced.",
            }.get(tid, ""),
            timeout_s=timeout,
            limits=Limits(max_input_bytes=400_000, max_output_bytes=400_000),
            idempotent=side == "none",
            documentation=desc + _DOC,
        )
        tools.append(Tool(d, a_model, GeometryOut, handler, _scopes(tid), _sources, _health))
    return [*tools, *cad_tools()]  # mesh CAD tools (vector.geometry.cad)
