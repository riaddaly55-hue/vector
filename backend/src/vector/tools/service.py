"""ToolService: the only way a tool runs.

    proposal -> schema validation -> permission evaluation (scopes, taint) -> Guardian
    -> (approval, when Guardian asks) -> execution (bounded) -> output validation
    -> untrusted envelope + provenance -> persistence + audit -> result

* An approval is bound to the exact tool, version, arguments and execution id (they are all
  in the Guardian request fingerprint); changing anything means a new execution and a new
  approval. Stored arguments are re-validated and re-digested before use.
* Taint is automatic: a proposal is tainted if its scope (run, assignment, conversation) has
  received any tool result before, or if it names results it was derived from.
* Every outcome is persisted with events and written to Guardian's audit log as ids and
  digests only (never file contents, page text or credentials).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import resource
import time
import uuid
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from typing import Any

from pydantic import ValidationError

from vector.guardian import Guardian
from vector.guardian.errors import ApprovalRequired, PermissionDenied
from vector.guardian.guardian import ApprovalStatus
from vector.guardian.models import ActionRequest, Actor, ActorKind, CapabilityRequest, Risk
from vector.persistence.models import (
    ContentTaintRow,
    ToolEventRow,
    ToolExecutionRecord,
    ToolTaintRow,
)
from vector.persistence.ports import Store
from vector.programming import WORKFLOW_EXEC_TOOL_IDS
from vector.tools.base import Tool, ToolContext
from vector.tools.models import (
    TERMINAL,
    Provenance,
    ToolDefinition,
    ToolError,
    args_digest,
    canonical,
)
from vector.tools.registry import ToolRegistry
from vector.tools.trust import envelope, wrap

MAX_CONCURRENT = 2  # Chromebook: at most two tool calls at once


def parse_actor(actor: str) -> Actor:
    kind, _, ident = actor.partition(":")
    try:
        return Actor(ActorKind(kind), ident or "unknown")
    except ValueError as exc:
        raise ToolError("invalid_actor", f"unknown actor kind {kind!r}") from exc


def scopes_of(origin: dict[str, Any]) -> list[str]:
    out = []
    for key in ("run_id", "assignment_id", "conversation_id", "request_id"):
        if origin.get(key):
            out.append(f"{key.removesuffix('_id')}:{origin[key]}")
    return out


def excerpt(out: dict[str, Any], limit: int = 3000) -> str:
    """Readable text from a tool output for agents (bounded)."""
    parts: list[str] = []
    if out.get("title"):
        parts.append(str(out["title"]))
    if isinstance(out.get("summary"), dict):
        parts.append(str(out["summary"].get("text", "")))
    if out.get("text"):
        parts.append(str(out["text"]))
    for r in out.get("results", []) or []:
        parts.append(f"- {r.get('title', '')} <{r.get('url', '')}> {r.get('snippet', '')}")
    for m in out.get("matches", []) or []:
        parts.append(f"{m.get('path')}:{m.get('line')}: {m.get('text')}")
    for e in out.get("entries", []) or []:
        parts.append(f"{e.get('type')} {e.get('path')}")
    if not parts:
        parts.append(canonical({k: v for k, v in out.items() if k != "source"}))
    return "\n".join(p for p in parts if p)[:limit]


MAX_NESTING_DEPTH = 3  # a tool -> its nested call -> that call's nested call
MAX_CHILDREN = 40  # nested calls one execution may make
#: what a tool with one of these side effects has begun cannot be taken back
EFFECTS = ("local_write", "device_control")
SHORT = 60.0  # seconds: the longest timeout of a change that may finish on its own
STOPPING = 5.0  # seconds to wait for a stopped execution to write its record


class ToolService:
    def __init__(
        self,
        store: Store,
        registry: ToolRegistry,
        guardian: Guardian,
        *,
        context: ToolContext | None = None,
        clock: Callable[[], datetime] | None = None,
        max_concurrent: int = MAX_CONCURRENT,
    ) -> None:
        self.store = store
        self.registry = registry
        self.guardian = guardian
        self.base = context or ToolContext()
        self._clock = clock or (lambda: datetime.now(UTC))
        self._sem = asyncio.Semaphore(max(1, min(max_concurrent, 4)))
        self._tasks: dict[str, asyncio.Task[Any]] = {}
        # running executions: (nesting depth, tool ids of the chain from the top-level call)
        self._lineage: dict[str, tuple[int, tuple[str, ...]]] = {}
        self._children: dict[str, int] = {}
        self._inside: dict[str, set[str]] = {}  # running calls made by a running call
        self._begun: set[str] = set()  # calls whose handler was started
        self._stopped: dict[str, str] = {}  # why a call was stopped, if not by the user
        self._cancels: dict[str, asyncio.Event] = {}
        self.max_concurrent = max(1, min(max_concurrent, 4))

    # ---- helpers ---------------------------------------------------------------------------

    def _ctx(self, actor: str = "user:owner", execution_id: str = "") -> ToolContext:
        b = self.base
        return ToolContext(
            workspace=b.workspace,
            web=b.web,
            search=b.search,
            scholarly=b.scholarly,
            summarizer=b.summarizer,
            compute=b.compute,
            engineering=b.engineering,
            programming=b.programming,
            discovery=b.discovery,
            concepts=b.concepts,
            design=b.design,
            geometry=b.geometry,
            reality=b.reality,
            perception=b.perception,
            earth=b.earth,
            forge=b.forge,
            lab=b.lab,
            projects=b.projects,
            research=b.research,
            actor=actor,
            execution_id=execution_id,
            cancel=self._cancels.setdefault(execution_id, asyncio.Event())
            if execution_id
            else asyncio.Event(),
        )

    def _event(self, uow: Any, eid: str, kind: str, detail: dict[str, Any]) -> None:
        uow.tools.add_tool_event(
            ToolEventRow(
                execution_id=eid, seq=0, kind=kind, detail=detail, created_at=self._clock()
            )
        )

    def _save(
        self,
        rec: ToolExecutionRecord,
        event: tuple[str, dict[str, Any]] | None = None,
        *,
        insert: bool = False,
    ) -> ToolExecutionRecord:
        rec = rec.model_copy(update={"updated_at": self._clock()})
        with self.store.transaction() as uow:
            (uow.tools.insert_execution if insert else uow.tools.update_execution)(rec)
            if event is not None:
                self._event(uow, rec.id, *event)
        return rec

    def _audit(
        self, actor: str, action: str, outcome: str, rec: ToolExecutionRecord, **extra: Any
    ) -> None:
        self.guardian.audit.append(
            actor,
            action,
            outcome,
            {
                "execution_id": rec.id,
                "tool": f"{rec.tool_id}@{rec.tool_version}",
                "args_digest": rec.args_digest,
                "tainted": rec.tainted,
                **extra,
            },
        )

    def _tool(self, tool_id: str) -> Tool:
        t = self.registry.get(tool_id)
        if t is None:
            raise ToolError("unknown_tool", f"no tool {tool_id!r} is registered", status=404)
        return t

    def _request(self, rec: ToolExecutionRecord) -> ActionRequest:
        return ActionRequest(
            tool=f"tool:{rec.tool_id}@{rec.tool_version}"[:128],
            capabilities=tuple(
                CapabilityRequest(name=c["name"], scope=c.get("scope")) for c in rec.capabilities
            ),
            risk=Risk(rec.risk),
            summary=f"{rec.tool_id} execution={rec.id} args={rec.args_digest}",
            tainted=rec.tainted,
        )

    def _validate(
        self, tool: Tool, arguments: dict[str, Any], actor: str
    ) -> tuple[Any, list[dict[str, Any]]]:
        if len(canonical(arguments).encode()) > tool.definition.limits.max_input_bytes * 20:
            raise ToolError("input_too_large", "arguments exceed the size limit", status=413)
        try:
            args = tool.input_model.model_validate(arguments)
        except ValidationError as exc:
            raise ToolError(
                "invalid_arguments",
                "the arguments do not match the input schema",
                status=422,
                errors=[f"{'.'.join(str(x) for x in e['loc'])}: {e['msg']}" for e in exc.errors()][
                    :20
                ],
            ) from exc
        caps = [{"name": n, "scope": s} for n, s in tool.scopes(args, self._ctx(actor))]
        return args, caps

    # ---- proposals ---------------------------------------------------------------------------

    async def submit(
        self,
        tool_id: str,
        arguments: dict[str, Any],
        *,
        actor: str,
        origin: dict[str, Any] | None = None,
        derived_from: list[str] | None = None,
        idempotency_key: str | None = None,
        within: str | None = None,
    ) -> ToolExecutionRecord:
        """Propose a tool call. Runs it now if Guardian allows it; otherwise the record says
        ``awaiting_approval`` (with the Guardian approval id) or ``refused``.

        ``within`` names a running execution that makes this call as part of its own work
        (an engineering analysis requesting its calculations). Guardian decides the call like
        any other; it runs inside the parent's concurrency slot instead of waiting for a new
        one, so a parent can never deadlock waiting for its own children."""
        lineage: tuple[int, tuple[str, ...]] | None = None
        if within is not None:
            if within not in self._tasks:
                raise ToolError("invalid_parent", "the parent execution is not running", status=409)
            depth, chain = self._lineage.get(within, (0, ()))
            if depth + 1 > MAX_NESTING_DEPTH:
                raise ToolError(
                    "nesting_limit",
                    f"nested tool calls are limited to depth {MAX_NESTING_DEPTH}",
                    status=429,
                )
            if tool_id in chain:
                raise ToolError(
                    "recursive_call",
                    f"{tool_id} is already running in this chain of nested calls",
                    status=409,
                )
            if self._children.get(within, 0) >= MAX_CHILDREN:
                raise ToolError(
                    "nesting_limit",
                    f"an execution may make at most {MAX_CHILDREN} nested tool calls",
                    status=429,
                )
            self._children[within] = self._children.get(within, 0) + 1
            lineage = (depth + 1, (*chain, tool_id))
            origin = {**(origin or {}), "parent_execution": within}
            if self.get_record(within).tainted:  # what a tainted call starts is tainted as well
                derived_from = [*(derived_from or []), within]
        rec = self.propose(
            tool_id,
            arguments,
            actor=actor,
            origin=origin,
            derived_from=derived_from,
            idempotency_key=idempotency_key,
        )
        if rec.status == "proposed":
            if lineage is not None and within is not None:
                self._lineage[rec.id] = lineage
                self._inside.setdefault(within, set()).add(rec.id)
            try:
                return await self._run(rec, nested=within is not None)
            finally:
                if within is not None and rec.id not in self._tasks:  # else when its task ends
                    self._inside.get(within, set()).discard(rec.id)
                self._lineage.pop(rec.id, None)
        return rec

    def propose(
        self,
        tool_id: str,
        arguments: dict[str, Any],
        *,
        actor: str,
        origin: dict[str, Any] | None = None,
        derived_from: list[str] | None = None,
        idempotency_key: str | None = None,
    ) -> ToolExecutionRecord:
        who = parse_actor(actor)
        origin = {k: str(v) for k, v in (origin or {}).items() if v is not None}
        tool = self._tool(tool_id)
        d = tool.definition
        digest = args_digest(d.id, d.version, arguments)
        if idempotency_key:
            with self.store.read() as uow:
                prior = uow.tools.find_idempotent(actor, tool_id, idempotency_key)
            if prior is not None:
                if prior.args_digest != digest:
                    raise ToolError(
                        "idempotency_conflict",
                        "this idempotency key was used with different arguments",
                        status=409,
                    )
                return prior
        now = self._clock()
        eid = str(uuid.uuid4())
        rec = ToolExecutionRecord(
            id=eid,
            tool_id=d.id,
            tool_version=d.version,
            actor=actor,
            status="proposed",
            arguments=arguments,
            args_digest=digest,
            fingerprint="",
            risk=d.risk,
            tainted=False,
            origin=origin,
            idempotency_key=idempotency_key,
            created_at=now,
            updated_at=now,
        )
        # 1. availability and schema / scope validation
        problem: ToolError | None = None
        if not self.registry.enabled(tool_id):
            problem = ToolError("tool_disabled", f"{tool_id} is disabled", status=409)
        else:
            health = self.registry.health(tool_id, self._ctx(actor))
            if not health["operational"]:
                problem = ToolError(
                    "tool_unavailable", "; ".join(health["reasons"]) or "unavailable", status=503
                )
        caps: list[dict[str, Any]] = []
        if problem is None:
            try:
                _, caps = self._validate(tool, arguments, actor)
            except ToolError as exc:
                problem = exc
        if problem is not None:
            rec = rec.model_copy(
                update={
                    "status": "refused",
                    "error": problem.to_dict(),
                    "arguments": {"withheld": "invalid arguments"},
                    "finished_at": now,
                }
            )
            rec = self._save(
                rec, ("refused", {"stage": "validation", **problem.to_dict()}), insert=True
            )
            self._audit(actor, f"tool.propose:{tool_id}", "refused", rec, code=problem.code)
            return rec
        # 2. taint: automatic, by scope and by declared derivation
        sources: list[dict[str, Any]] = []
        with self.store.read() as uow:
            for t in uow.tools.taints(scopes_of(origin)):
                sources.append({"scope": t.scope, "execution_id": t.execution_id})
            for c in uow.research.content_taints(scopes_of(origin)):
                sources.append({"scope": c.scope, "content": c.ref, "kind": c.kind})
            for ref in derived_from or []:
                prior = uow.tools.get_execution(ref)
                if prior is None:
                    raise ToolError(
                        "unknown_source", f"derived_from {ref} does not exist", status=422
                    )
                sources.append({"derived_from": ref})
        rec = rec.model_copy(
            update={"capabilities": caps, "tainted": bool(sources), "taint_sources": sources[:50]}
        )
        rec = rec.model_copy(update={"fingerprint": self._request(rec).fingerprint()})
        rec = self._save(
            rec,
            (
                "proposed",
                {"actor": actor, "origin": origin, "capabilities": caps, "tainted": rec.tainted},
            ),
            insert=True,
        )
        # 3. Guardian
        decision = self.guardian.authorize(who, self._request(rec))
        info = decision.model_dump(mode="json")
        if decision.verdict.value == "allow":
            return self._save(
                rec.model_copy(update={"decision": info}), ("authorized", {"rule": decision.rule})
            )
        if decision.verdict.value == "ask":
            return self._save(
                rec.model_copy(
                    update={
                        "decision": info,
                        "status": "awaiting_approval",
                        "approval_id": decision.approval_id,
                    }
                ),
                (
                    "approval_requested",
                    {
                        "approval_id": decision.approval_id,
                        "rule": decision.rule,
                        "reason": decision.reason,
                    },
                ),
            )
        return self._save(
            rec.model_copy(
                update={
                    "decision": info,
                    "status": "refused",
                    "finished_at": now,
                    "error": {"code": "guardian_refused", "message": decision.reason},
                }
            ),
            ("refused", {"stage": "guardian", "rule": decision.rule}),
        )

    # ---- approved execution ----------------------------------------------------------------

    async def execute_approved(self, execution_id: str, *, by: str) -> ToolExecutionRecord:
        """Run an execution whose Guardian approval the user granted. Only the user may
        trigger it; the approval is consumed for the stored request exactly."""
        if not by.startswith("user:"):
            raise ToolError(
                "forbidden", "only the user can trigger an approved execution", status=403
            )
        rec = self.get_record(execution_id)
        if execution_id in self._tasks:  # a second click while it waits for a place
            raise ToolError("invalid_state", "the execution has been started", status=409)
        if rec.status != "awaiting_approval" or not rec.approval_id:
            raise ToolError("invalid_state", f"execution is {rec.status}", status=409)
        approval = self.guardian.get_approval(rec.approval_id)
        if approval is None or approval.status in (ApprovalStatus.EXPIRED,):
            return self._save(
                rec.model_copy(
                    update={
                        "status": "expired",
                        "finished_at": self._clock(),
                        "error": {
                            "code": "approval_unavailable",
                            "message": "the approval expired or could not be found; propose again",
                        },
                    }
                ),
                ("expired", {}),
            )
        if approval.status is ApprovalStatus.DENIED:
            return self._save(
                rec.model_copy(
                    update={
                        "status": "refused",
                        "finished_at": self._clock(),
                        "error": {
                            "code": "approval_denied",
                            "message": "the user denied the request",
                        },
                    }
                ),
                ("refused", {"stage": "approval"}),
            )
        if approval.status is ApprovalStatus.PENDING:
            raise ToolError("approval_pending", "the approval has not been granted yet", status=409)
        return await self._run(rec, approval_id=rec.approval_id, triggered_by=by)

    async def _run(
        self,
        rec: ToolExecutionRecord,
        *,
        approval_id: str | None = None,
        triggered_by: str | None = None,
        nested: bool = False,
    ) -> ToolExecutionRecord:
        tool = self._tool(rec.tool_id)
        d = tool.definition
        # re-validate what is stored: any material change invalidates the authorization
        try:
            if d.version != rec.tool_version:
                raise ToolError("tool_changed", "the tool version changed since the proposal")
            if args_digest(d.id, d.version, rec.arguments) != rec.args_digest:
                raise ToolError("arguments_changed", "stored arguments do not match their digest")
            args, caps = self._validate(tool, rec.arguments, rec.actor)
            if caps != rec.capabilities:
                raise ToolError(
                    "scope_changed",
                    "the resolved scope changed since the proposal "
                    "(for example a path now resolves elsewhere)",
                )
            self.guardian.permit(
                parse_actor(rec.actor), self._request(rec), approval_id=approval_id
            )
        except (ToolError, PermissionDenied, ApprovalRequired) as exc:
            err = (
                exc.to_dict()
                if isinstance(exc, ToolError)
                else {"code": "guardian_refused", "message": str(exc)}
            )
            self._audit(
                triggered_by or rec.actor,
                f"tool.execute:{rec.tool_id}",
                "refused",
                rec,
                code=err["code"],
            )
            return self._save(
                rec.model_copy(
                    update={"status": "refused", "error": err, "finished_at": self._clock()}
                ),
                ("refused", {"stage": "pre_execution", **err}),
            )
        cancel = self._cancels.setdefault(rec.id, asyncio.Event())
        task = asyncio.create_task(
            self._execute(rec, tool, args, approval_id, triggered_by, cancel, nested)
        )
        self._tasks[rec.id] = task
        self._lineage.setdefault(rec.id, (0, (rec.tool_id,)))

        def ended(_: asyncio.Task[Any]) -> None:
            # with the task, not with who waits for it: until then it can be cancelled by its id
            self._tasks.pop(rec.id, None)
            self._lineage.pop(rec.id, None)
            self._children.pop(rec.id, None)
            self._inside.pop(rec.id, None)
            self._cancels.pop(rec.id, None)
            self._stopped.pop(rec.id, None)
            self._begun.discard(rec.id)
            for calls in self._inside.values():
                calls.discard(rec.id)

        task.add_done_callback(ended)
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            # whoever asked is gone (chat stopped, a step out of time): the work ends as well,
            # with everything it started, and is recorded as cancelled. Only a short change of a
            # file or device that has begun is left to finish, so that its record tells the truth
            short = d.side_effect in EFFECTS and d.timeout_s <= SHORT
            if not task.done() and not (rec.id in self._begun and short):
                self._stopped.setdefault(rec.id, "the request it was made for has ended")
                cancel.set()
                self._stop_inside(rec.id)
                await asyncio.wait({task}, timeout=STOPPING)
            raise

    async def _execute(
        self,
        rec: ToolExecutionRecord,
        tool: Tool,
        args: Any,
        approval_id: str | None,
        triggered_by: str | None,
        cancel: asyncio.Event,
        nested: bool = False,
    ) -> ToolExecutionRecord:
        d = tool.definition
        queued = time.monotonic()
        async with contextlib.nullcontext() if nested else self._place(cancel):
            if cancel.is_set():  # stopped while it waited: nothing of it may happen
                finished = self._clock()
                stopped = {"code": "cancelled", "message": self._why(rec, d)}
                rec = self._save(
                    rec.model_copy(
                        update={"status": "cancelled", "error": stopped, "finished_at": finished}
                    ),
                    ("cancelled", {"stage": "queued"}),
                )
                self._audit(rec.actor, f"execute:{rec.tool_id}", "cancelled", rec,
                            approval_id=approval_id, triggered_by=triggered_by)  # fmt: skip
                return rec
            self._begun.add(rec.id)
            started = self._clock()
            rec = self._save(
                rec.model_copy(update={"status": "running", "started_at": started}),
                (
                    "started",
                    {
                        "approval_id": approval_id,
                        "triggered_by": triggered_by,
                        "queued_ms": int((time.monotonic() - queued) * 1000),
                    },
                ),
            )
            ctx = self._ctx(rec.actor, rec.id)
            ctx.cancel, ctx.origin, ctx.tainted = cancel, dict(rec.origin), rec.tainted
            rss0 = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            t0 = time.monotonic()
            status, error, out = "completed", None, None
            runner: asyncio.Future[Any] = asyncio.ensure_future(tool.handler(args, ctx))
            waiter = asyncio.create_task(cancel.wait())
            try:
                async with asyncio.timeout(d.timeout_s):
                    done, _ = await asyncio.wait(
                        {runner, waiter}, return_when=asyncio.FIRST_COMPLETED
                    )
                if runner in done:
                    out = runner.result()
                else:
                    runner.cancel()
                    self._stop_inside(rec.id)
                    status, error = (
                        "cancelled",
                        {"code": "cancelled", "message": self._why(rec, d)},
                    )
            except TimeoutError:
                runner.cancel()
                self._stop_inside(rec.id)
                status, error = (
                    "timed_out",
                    {"code": "timeout", "message": f"no result within {d.timeout_s:g}s"},
                )
            except ToolError as exc:
                status, error = "failed", exc.to_dict()
            except Exception as exc:  # a tool bug must not leak or crash the service
                status, error = "failed", {"code": "internal_error", "message": type(exc).__name__}
            finally:
                waiter.cancel()
            if status == "failed" and cancel.is_set():  # it stopped itself because it was told to
                status, error = (
                    "cancelled",
                    {"code": "cancelled", "message": self._why(rec, d)},
                )
            metrics = {
                "duration_ms": int((time.monotonic() - t0) * 1000),
                "max_rss_kb_before": rss0,
                "max_rss_kb_after": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            }
            result: dict[str, Any] = {}
            prov: dict[str, Any] = {}
            if status == "completed" and out is not None:
                try:
                    validated = tool.output_model.model_validate(out.model_dump())
                    data = validated.model_dump(mode="json")
                    size = len(json.dumps(data, ensure_ascii=False).encode())
                    metrics["output_bytes"] = size
                    if size > d.limits.max_output_bytes:
                        raise ToolError(
                            "output_too_large",
                            f"output is {size} bytes; limit {d.limits.max_output_bytes}",
                        )
                    kind, ref, digest, texts = tool.sources(args, validated)
                    p = Provenance(
                        source_kind=kind,
                        ref=ref[:2048],
                        retrieved_at=self._clock(),
                        tool_id=d.id,
                        execution_id=rec.id,
                        digest=digest,
                    )
                    result = envelope(data, p, texts)
                    prov = p.model_dump(mode="json")
                except ValidationError:
                    status, error = (
                        "failed",
                        {"code": "invalid_output", "message": "the tool output failed validation"},
                    )
                except ToolError as exc:
                    status, error = "failed", exc.to_dict()
            finished = self._clock()
            rec = rec.model_copy(
                update={
                    "status": status,
                    "result": result,
                    "provenance": prov,
                    "error": error or {},
                    "metrics": metrics,
                    "finished_at": finished,
                }
            )
            with self.store.transaction() as uow:
                uow.tools.update_execution(rec.model_copy(update={"updated_at": finished}))
                self._event(
                    uow,
                    rec.id,
                    status,
                    {
                        "duration_ms": metrics["duration_ms"],
                        "output_bytes": metrics.get("output_bytes"),
                        "suspicious_instructions": len(result.get("suspicious_instructions", [])),
                        "error": (error or {}).get("code"),
                    },
                )
                if status == "completed":
                    for scope in [*scopes_of(rec.origin), f"execution:{rec.id}"]:
                        uow.tools.add_taint(
                            ToolTaintRow(scope=scope, execution_id=rec.id, created_at=finished)
                        )
            self._audit(
                rec.actor,
                f"execute:{rec.tool_id}",
                "ok" if status == "completed" else status,
                rec,
                approval_id=approval_id,
                triggered_by=triggered_by,
                error=(error or {}).get("code"),
            )
            self._cancels.pop(rec.id, None)
            return rec

    @contextlib.asynccontextmanager
    async def _place(self, cancel: asyncio.Event) -> AsyncIterator[None]:
        """A free place for a call, or straight on if it is cancelled while it waits."""
        got = asyncio.ensure_future(self._sem.acquire())
        stop = asyncio.ensure_future(cancel.wait())
        try:
            await asyncio.wait({got, stop}, return_when=asyncio.FIRST_COMPLETED)
            yield
        finally:
            stop.cancel()
            if got.done() and not got.cancelled():
                self._sem.release()
            else:
                got.cancel()
                got.add_done_callback(lambda f: None if f.cancelled() else self._sem.release())

    def _why(self, rec: ToolExecutionRecord, d: ToolDefinition) -> str:
        why = self._stopped.get(rec.id)
        text = f"stopped: {why}" if why else "cancelled by the user"
        if rec.id in self._begun and d.side_effect in EFFECTS:
            text += "; it had begun, so the change may have happened"
        return text

    def _stop_inside(self, execution_id: str) -> None:
        """A call that ends early takes the calls it made with it."""
        for child in list(self._inside.get(execution_id, ())):
            if child in self._tasks:
                self._stopped.setdefault(child, "the run that started it has ended")
                self._cancels.setdefault(child, asyncio.Event()).set()

    # ---- control -------------------------------------------------------------------------

    def cancel(self, execution_id: str, *, by: str) -> ToolExecutionRecord:
        if not by.startswith("user:"):
            raise ToolError("forbidden", "only the user can cancel tool executions", status=403)
        rec = self.get_record(execution_id)
        if rec.status in TERMINAL and execution_id not in self._tasks:
            raise ToolError("invalid_state", f"execution is already {rec.status}", status=409)
        if execution_id in self._tasks:  # running, or allowed and waiting for a place
            self._cancels.setdefault(execution_id, asyncio.Event()).set()
            with self.store.transaction() as uow:
                self._event(uow, execution_id, "cancel_requested", {"by": by})
            return rec
        self._audit(by, f"tool.cancel:{rec.tool_id}", "ok", rec)
        return self._save(
            rec.model_copy(
                update={
                    "status": "cancelled",
                    "finished_at": self._clock(),
                    "error": {"code": "cancelled", "message": f"cancelled by {by}"},
                }
            ),
            ("cancelled", {"by": by}),
        )

    def withdraw(self, execution_id: str, why: str) -> None:
        """A nested call that waits for an approval nobody will use any more. This only takes a
        question away from the user; it never grants anything."""
        rec = self.get_record(execution_id)
        if rec.status != "awaiting_approval" or not rec.origin.get("parent_execution"):
            return
        if rec.approval_id:
            self.guardian.withdraw(rec.approval_id, why)
        self._save(
            rec.model_copy(
                update={
                    "status": "expired",
                    "finished_at": self._clock(),
                    "error": {"code": "withdrawn", "message": why},
                }
            ),
            ("expired", {"reason": why}),
        )

    def mark_untrusted(self, scope: str, ref: str, kind: str) -> None:
        """Record that untrusted material without a tool execution (quoted or pasted text,
        an uploaded document) entered ``scope``; later proposals from it are tainted."""
        with self.store.transaction() as uow:
            uow.research.add_content_taint(
                ContentTaintRow(scope=scope, ref=ref[:300], kind=kind, created_at=self._clock())
            )

    def recover(self) -> dict[str, int]:
        """At startup: running executions were interrupted. Executions waiting for approval
        keep waiting when their Guardian approval survived the restart (approvals are durable)
        and is still pending or approved; otherwise they are marked expired."""
        counts = {"interrupted": 0, "expired": 0, "awaiting_approval": 0}
        with self.store.read() as uow:
            stale = list(
                uow.tools.executions(
                    statuses=["running", "awaiting_approval", "proposed"], limit=100_000
                )
            )
        for rec in stale:
            if rec.status == "awaiting_approval" and rec.approval_id:
                approval = self.guardian.get_approval(rec.approval_id)
                if approval is not None and approval.status.value in ("pending", "approved"):
                    counts["awaiting_approval"] += 1
                    continue
            new = "interrupted" if rec.status == "running" else "expired"
            counts[new] += 1
            message = "the server restarted"
            if new == "expired":
                message += "; the approval expired or was not created"
            self._save(
                rec.model_copy(
                    update={
                        "status": new,
                        "finished_at": self._clock(),
                        "error": {"code": new, "message": message},
                    }
                ),
                (new, {"reason": "restart"}),
            )
        return counts

    # ---- inspection --------------------------------------------------------------------------

    def get_record(self, execution_id: str) -> ToolExecutionRecord:
        with self.store.read() as uow:
            rec = uow.tools.get_execution(execution_id)
        if rec is None:
            raise ToolError("not_found", "execution not found", status=404)
        return rec

    def view(self, execution_id: str) -> dict[str, Any]:
        rec = self.get_record(execution_id)
        with self.store.read() as uow:
            events = list(uow.tools.tool_events(execution_id))
        return {
            **rec.model_dump(mode="json"),
            "events": [e.model_dump(mode="json") for e in events],
        }

    def history(
        self,
        *,
        statuses: list[str] | None = None,
        tool_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[ToolExecutionRecord]:
        with self.store.read() as uow:
            return list(
                uow.tools.executions(statuses=statuses, tool_id=tool_id, limit=limit, offset=offset)
            )

    def deliverable(self, execution_id: str) -> dict[str, Any]:
        """The form in which a result is handed to an agent: provenance, an excerpt and the
        same excerpt fenced as untrusted data. Never trusted, never instructions."""
        rec = self.get_record(execution_id)
        prov = rec.provenance or {}
        out = (rec.result or {}).get("output") or {}
        text = excerpt(out) if rec.status == "completed" else ""
        item: dict[str, Any] = {
            "execution_id": rec.id,
            "tool_id": rec.tool_id,
            "status": rec.status,
            "trust": "untrusted",
            "origin": rec.origin,
            "approval_id": rec.approval_id,
            "ref": prov.get("ref"),
            "retrieved_at": prov.get("retrieved_at"),
            "excerpt": text,
            "suspicious_instructions": (rec.result or {}).get("suspicious_instructions", []),
            "error": rec.error or None,
        }
        verification = out.get("verification") if isinstance(out, dict) else None
        if isinstance(verification, dict) and "status" in verification:
            # computation tools: the verification status of the result travels with it
            item["verification_status"] = verification["status"]
            item["computation_id"] = out.get("computation_id")
            if out.get("operation") == "science.simulate_ode":
                res = out.get("result") or {}
                item["simulation"] = {
                    "simulation_id": out.get("computation_id"),
                    "name": res.get("name"),
                    "specification_digest": (out.get("reproducibility") or {}).get(
                        "request_digest"
                    ),
                    "final": res.get("final"),
                    "warnings": out.get("warnings", []),
                }
        if (
            rec.tool_id == "engineering.analyze"
            and isinstance(out, dict)
            and out.get("analysis_id")
        ):
            item["engineering"] = {
                k: out.get(k)
                for k in (
                    "analysis_id",
                    "status",
                    "overall",
                    "verification_status",
                    "selection",
                    "missing",
                    "problem_digest",
                )
            }
        if rec.tool_id.startswith("programming.") and isinstance(out, dict):
            # static analysis results: status and the not-executed statement travel with them
            item["programming"] = {
                "tool_id": rec.tool_id,
                "record_id": out.get("record_id") or out.get("patch_id"),
                "status": out.get("status"),
                "confirmed": out.get("confirmed"),
                "statement": out.get("statement"),
                # only the approved workflow tools run a process (tests, git); static ones never do
                "executed": rec.tool_id in WORKFLOW_EXEC_TOOL_IDS,
                "reproduced": rec.tool_id in WORKFLOW_EXEC_TOOL_IDS,
            }
        if rec.tool_id.startswith("discovery.") and isinstance(out, dict):
            # discovery results: hypotheses are proposals and gaps are local, always
            item["discovery"] = {
                "tool_id": rec.tool_id,
                "discovery_id": out.get("discovery_id"),
                "hypothesis": out.get("hypothesis"),
                "status": out.get("status"),
                "evidence": [
                    {
                        k: e.get(k)
                        for k in (
                            "id",
                            "step",
                            "tool",
                            "outcome",
                            "execution_id",
                            "verification_status",
                        )
                    }
                    for e in (out.get("evidence") or [])
                    if isinstance(e, dict)
                ][:8],
                "hypotheses_are_findings": False,
                "novelty": "local_only",
            }
        if rec.tool_id.startswith("concepts.") and isinstance(out, dict):
            # concept results: an investigation, never an invention or a demonstration
            ov: dict[str, Any] = out.get("overview") or {}
            cls: dict[str, Any] = out.get("classification") or {}
            item["concept"] = {
                "tool_id": rec.tool_id,
                "concept_id": out.get("concept_id"),
                "status": out.get("status") or ov.get("status"),
                "classification": cls.get("classification") or ov.get("classification"),
                "demonstrated": False,
                "note": "an investigation, not an invention: computed or reported results do "
                "not show that the concept works",
            }
        if rec.status == "completed" and prov:
            item["content"] = wrap(text, Provenance.model_validate(prov), limit=3000)
        return item

    def describe_for_agents(self, ids: list[str]) -> list[dict[str, Any]]:
        return self.registry.for_agents(self._ctx(), ids)

    def health(self) -> list[dict[str, Any]]:
        ctx = self._ctx()
        return [self.registry.health(t.definition.id, ctx) for t in self.registry.list()]
