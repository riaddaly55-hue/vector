"""Research Engine v0: runs the traceable research workflow and persists every stage.

Workflow (each stage stores a structured output in ``research_stage``):
receive -> understand -> scope -> subquestions -> plan -> source_categories -> discover ->
acquire -> extract -> classify -> agents -> interpret -> compare -> contradictions -> gaps
-> hypotheses -> report -> traceability -> memory.

* Runs are immutable. Continuing a research project starts a new run with the *same*
  specification (the objective is never changed), reuses everything already acquired and
  picks up retrievals the user approved in the meantime.
* Network access happens only through the tool service as ``agent:research``; Guardian
  decides and the user approves. Pending approvals block only the stages that need them;
  the report is still produced and says exactly what is incomplete and why.
* Works with no search provider and no model: the report then states which stages could
  not be completed.
"""

from __future__ import annotations

import asyncio
import contextlib
import re
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from vector.jobs import JobQueue, hold
from vector.kernel import content
from vector.knowledge import KnowledgeGraph
from vector.memory.models import SourceRef
from vector.persistence.models import (
    ResearchCitationRow,
    ResearchDocumentRow,
    ResearchEvidenceRow,
    ResearchItemRow,
    ResearchProjectRow,
    ResearchReportRow,
    ResearchRunRow,
    ResearchSourceRow,
    ResearchStageRow,
)
from vector.persistence.ports import Store
from vector.research import (
    acquisition,
    compare,
    gaps,
    hypotheses,
    plan,
    quality,
    question,
    relevance,
    synthesis,
)
from vector.research import report as reporting
from vector.research import scope as scoping
from vector.research.evidence import extract
from vector.research.interpret import InterpretError, interpret, translate
from vector.research.models import STAGES, Evidence, ResearchSpec
from vector.research.sources import (
    Discovery,
    DiscoveryContext,
    SourceCandidate,
    default_providers,
)
from vector.simulation import OPERATION as SIMULATE

PRIVACY = {"public": 0, "personal": 1, "confidential": 2}
ROLES = {
    "research": "source discovery, acquisition and evidence collection (tool calls are made "
    "as agent:research and authorised by Guardian)",
    "scientific": "interpretation of scientific findings (agent review; model interpretation "
    "when selected)",
    "mathematics": "quantitative relationships in reported values (no computation tool exists "
    "in this milestone)",
    "data_analysis": "supported datasets (CSV sources)",
    "verification": "claims, references and inconsistencies (traceability check and agent review)",
    "coordinator": "consolidation of agent results without manufacturing consensus",
}


class ResearchError(Exception):
    def __init__(self, code: str, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


def _now() -> datetime:
    return datetime.now(UTC)


class ResearchEngine:
    def __init__(
        self,
        store: Store,
        *,
        tools: Any = None,
        memory: Any = None,
        coordinator: Any = None,
        router: Any = None,
        providers: list[Any] | None = None,
        clock: Callable[[], datetime] = _now,
    ) -> None:
        self.store = store
        self.tools = tools
        self.memory = memory
        self.coordinator = coordinator
        self.router = router
        self.providers = providers if providers is not None else default_providers()
        self._clock = clock
        # Durable job ledger (ADR-0031). When set, every run is a ``research.run`` job: one run
        # per research across processes, its lease renewed while it works, and its outcome or
        # interruption recorded. Unset in library use and most tests.
        self.jobs: JobQueue | None = None
        # Knowledge graph (ADR-0032), set by the app: re-projected after every finished run,
        # upload and evidence decision. Best effort: the graph is derived and rebuildable.
        self.knowledge: KnowledgeGraph | None = None
        self._tasks: set[asyncio.Task[Any]] = set()

    # ---- public API ---------------------------------------------------------------------

    def asked_in(self, origin: dict[str, Any]) -> tuple[str | None, str]:
        """Project and privacy of the chat request a research comes from. A request that cannot
        be found counts as confidential; without any (the workspace) it is personal."""
        task_id = origin.get("core")
        conversation = origin.get("conversation") or origin.get("conversation_id")
        if not task_id and not conversation:
            return None, "personal"
        with self.store.read() as uow:
            task = uow.tasks.get(str(task_id)) if task_id else None
            conv = uow.conversations.get(str(conversation)) if conversation else None
        known = (task.understanding if task else {}) or {}
        level = str(known.get("route_privacy") or known.get("privacy") or "confidential")
        return (conv.project_id if conv else None), level if level in PRIVACY else "confidential"

    async def create(
        self,
        text: str,
        *,
        actor: str,
        project_id: str | None = None,
        privacy: str = "personal",
        options: dict[str, Any] | None = None,
        background: bool = False,
        foreign: bool = False,
    ) -> dict[str, Any]:
        """``foreign``: the question was made from retrieved material. Then every search of this
        research asks the owner, and no model reads the question in the owner's name."""
        self._user(actor)
        if not text.strip():
            raise ResearchError("invalid", "the research question is empty")
        if privacy not in PRIVACY:
            raise ResearchError("invalid", f"unknown privacy {privacy!r}")
        levels = [privacy]
        with self.store.read() as uow:
            if project_id is not None:
                project = uow.projects.get(project_id)
                if project is None:
                    raise ResearchError("not_found", "project not found", 404)
                levels.append(str(project.metadata.get("privacy", "personal")))
        now = self._clock()
        spec = question.understand(text)
        row = ResearchProjectRow(
            id=uuid.uuid4().hex,
            project_id=project_id,
            title=spec.question[:200],
            question=text,
            language=spec.language,
            privacy=max(levels, key=lambda p: PRIVACY.get(p, 1)),
            status="created",
            created_at=now,
            updated_at=now,
        )
        with self.store.transaction() as uow:
            uow.research.insert_research(row)
        if self.tools is not None:
            if foreign or content.has_untrusted(text):
                kind = "retrieved" if foreign else "user_quoted"
                self.tools.mark_untrusted(f"request:{row.id}", "question", kind)
            elif row.privacy == "confidential":  # leaves this computer only when the owner agrees
                self.tools.mark_untrusted(f"request:{row.id}", "question", "confidential")
        if foreign:
            options = {**(options or {}), "foreign": True}
        return await self.run(row.id, actor=actor, options=options, background=background)

    async def run(
        self,
        research_id: str,
        *,
        actor: str,
        options: dict[str, Any] | None = None,
        background: bool = False,
    ) -> dict[str, Any]:
        """Start a run (the first one, or a continuation with the same specification).

        ``background``: return the new ``running`` run at once and let it work on; its progress
        and outcome are read with ``get_run``. Otherwise wait for it to finish."""
        self._user(actor)
        with self.store.read() as uow:
            research = uow.research.get_research(research_id)
            if research is None:
                raise ResearchError("not_found", "research not found", 404)
            runs = list(uow.research.research_runs(research_id))
        # a continuation without options keeps the options of the previous run
        inherited = dict(runs[-1].summary.get("options") or {}) if runs else {}
        opts = {
            "max_sources": None,
            "mode": "rules",
            "agents": True,
            **inherited,
            **(options or {}),
        }
        if opts["mode"] not in ("rules", "model"):
            raise ResearchError("invalid", f"unknown mode {opts['mode']!r}")
        if any(r.status == "running" for r in runs):
            raise ResearchError("invalid_state", "a run of this research is in progress", 409)
        now = self._clock()
        run = ResearchRunRow(
            id=uuid.uuid4().hex,
            research_id=research_id,
            seq=len(runs) + 1,
            status="running",
            mode=str(opts["mode"]),
            summary={
                "options": {k: v for k, v in opts.items() if k != "providers"},
                "continuation_of": runs[-1].id if runs else None,
            },
            created_at=now,
            updated_at=now,
        )
        job = None
        if self.jobs is not None:
            row, created = self.jobs.enqueue(
                "research.run",
                {"research_id": research_id, "run_id": run.id},
                dedup_key=f"research:{research_id}",
            )
            if not created:  # another process is running this research
                raise ResearchError("invalid_state", "a run of this research is in progress", 409)
            job = self.jobs.claim_id(row.id)
            run.summary["job_id"] = job.id
        try:
            with self.store.transaction() as uow:
                uow.research.insert_research_run(run)
        except Exception:
            if job is not None and self.jobs is not None:
                self.jobs.fail(job.id, {"code": "not_started"}, retryable=False)
            raise
        # the specification of the first run that recorded one (a run cut off before it understood
        # the question has none; the continuation then understands it afresh)
        prior = next((r.spec for r in runs if r.spec), None)
        # who asked: not kept with the options, so that a continuation has its own
        work = self._work(research, run, prior, {**opts, "actor": actor})
        if job is not None and self.jobs is not None:
            work = hold(self.jobs, job, work)
        if background:
            task = asyncio.get_running_loop().create_task(work)
            self._tasks.add(task)
            task.add_done_callback(self._settled)
            return self.get_run(run.id)
        await work
        return self.get_run(run.id)

    def _settled(self, task: asyncio.Task[Any]) -> None:
        self._tasks.discard(task)
        if not task.cancelled():
            task.exception()  # already recorded on the run and the job; mark it retrieved

    async def drain(self) -> None:
        """Stop background runs (shutdown): each is recorded as interrupted."""
        tasks = list(self._tasks)
        for t in tasks:
            t.cancel()
        for t in tasks:
            with contextlib.suppress(BaseException):
                await t

    async def _work(
        self,
        research: Any,
        run: ResearchRunRow,
        spec: Any,
        opts: dict[str, Any],
    ) -> dict[str, Any]:
        try:
            await self._execute(research, run, spec, opts)
            if self.knowledge is not None:
                self.knowledge.try_sync_research(run.research_id)
        except asyncio.CancelledError:
            self._end(run.id, "interrupted", "interrupted", "the run was stopped")
            raise
        except Exception as exc:
            self._end(run.id, "failed", type(exc).__name__, str(exc))
            raise
        return {"research_id": run.research_id, "run_id": run.id}

    def _end(self, run_id: str, status: str, code: str, message: str) -> None:
        with self.store.transaction() as uow:
            cur = uow.research.get_research_run(run_id)
            if cur is not None and cur.status == "running":
                uow.research.update_research_run(
                    cur.model_copy(
                        update={
                            "status": status,
                            "error": {"code": code, "message": message[:500]},
                            "finished_at": self._clock(),
                            "updated_at": self._clock(),
                        }
                    )
                )

    def upload(self, research_id: str, filename: str, data: bytes, *, actor: str) -> dict[str, Any]:
        self._user(actor)
        with self.store.read() as uow:
            if uow.research.get_research(research_id) is None:
                raise ResearchError("not_found", "research not found", 404)
        try:
            row = acquisition.upload(self.store, research_id, filename, data, self._clock())
        except ValueError as exc:
            raise ResearchError("unsupported_document", str(exc), 422) from exc
        except Exception as exc:  # ToolError from the extractor
            code = getattr(exc, "code", "malformed_document")
            raise ResearchError(code, str(exc), 422) from exc
        if self.tools is not None:
            # Uploaded content is untrusted: later tool actions in this research are tainted.
            self.tools.mark_untrusted(
                f"request:{research_id}", f"upload:{row.id}", "uploaded_document"
            )
        if self.knowledge is not None:
            self.knowledge.try_sync_research(research_id)
        return self.source(row.id)

    def set_evidence_status(
        self, evidence_id: str, status: str, *, actor: str, note: str = ""
    ) -> dict[str, Any]:
        """Only the user may mark evidence as verified, an established fact, or rejected."""
        self._user(actor)
        allowed = {"user_verified", "rejected", "established_fact"}
        if status not in allowed:
            raise ResearchError("invalid", f"status must be one of {sorted(allowed)}")
        with self.store.transaction() as uow:
            row = uow.research.get_evidence(evidence_id)
            if row is None:
                raise ResearchError("not_found", "evidence not found", 404)
            body = dict(row.body)
            history = [
                *body.get("user_decisions", []),
                {
                    "status": status,
                    "by": actor,
                    "note": note[:500],
                    "at": self._clock().isoformat(),
                },
            ]
            update: dict[str, Any] = {"updated_at": self._clock()}
            if status == "established_fact":
                body["evidence_type"] = "established_fact"
                body["verification_status"] = "user_verified"
                update.update(evidence_type="established_fact", verification_status="user_verified")
            else:
                body["verification_status"] = status
                update["verification_status"] = status
            body["user_decisions"] = history
            update["body"] = body
            uow.research.update_evidence(row.model_copy(update=update))
        if self.knowledge is not None:
            self.knowledge.try_sync_research(row.research_id)
        return {"evidence_id": evidence_id, **update, "updated_at": update["updated_at"]}

    def recover(self) -> int:
        """Runs left ``running`` by a stopped process are marked ``interrupted``."""
        n = 0
        with self.store.transaction() as uow:
            for r in uow.research.research_runs(statuses=["running"]):
                uow.research.update_research_run(
                    r.model_copy(
                        update={
                            "status": "interrupted",
                            "finished_at": self._clock(),
                            "error": {"code": "interrupted", "message": "the server restarted"},
                        }
                    )
                )
                n += 1
        return n

    # ---- inspection ---------------------------------------------------------------------

    def index(self, *, project_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        with self.store.read() as uow:
            return [
                r.model_dump(mode="json")
                for r in uow.research.list_research(project_id=project_id, limit=limit)
            ]

    def answer(self, which: str = "") -> tuple[dict[str, Any], str]:
        """The answer of the latest research (or the one with this id or these words in its
        question), as data and as text."""
        items = self.index(limit=200)
        words = which.casefold().split()
        found = [
            r
            for r in items
            if which == r["id"] or all(w in r["question"].casefold() for w in words)
        ]
        if not found:
            raise ResearchError(
                "not_found", "no such research" if items else "there is no research yet", 404
            )
        first = max(found, key=lambda r: r["created_at"])
        view = self.get(first["id"])
        waiting = len(self.pending_executions(first["id"]))
        data: dict[str, Any] = {
            "id": first["id"],
            "question": first["question"],
            "status": view["runs"][-1]["status"] if view["runs"] else "created",
            "waiting": waiting,
            "answer": None,
            "confidence": "",
            "value": None,
            "unit": "",
        }
        wait = f"{waiting} search(es) or paper(s) wait for approval in the Research workspace."
        # a continuation that is still running does not hide the answer of the run before it
        for run in reversed(view["runs"]):
            report = self.get_run(run["id"]).get("report") or {}
            body = (report.get("body") or {}).get("answer")
            if body and (body["figure"] or body["points"]):
                fig = body["figure"] or {}
                data |= {"answer": body, "confidence": fig.get("confidence", "")}
                data |= {"value": fig["middle"], "unit": fig["unit"]} if fig else {}
                text = f"{data['question']}\n{synthesis.plain_text(body)}"
                return data, text + (f"\n\n{wait}" if waiting else "")
        state = str(data["status"]).replace("_", " ")
        return data, f"{data['question']}\n" + (
            wait if waiting else f"No answer from sources yet; the research is {state}."
        )

    def get(self, research_id: str) -> dict[str, Any]:
        with self.store.read() as uow:
            r = uow.research.get_research(research_id)
            if r is None:
                raise ResearchError("not_found", "research not found", 404)
            return {
                "research": r.model_dump(mode="json"),
                "runs": [
                    x.model_dump(mode="json", exclude={"spec"})
                    for x in uow.research.research_runs(research_id)
                ],
                "sources": [s.model_dump(mode="json") for s in uow.research.sources([r.id])],
                "citations": [c.model_dump(mode="json") for c in uow.research.citations(r.id)],
                "calculations": [
                    reporting.calculation(c.record, c.context)
                    for c in uow.scientific.computations(research_id=r.id, limit=100)
                    if c.operation != SIMULATE
                ],
                "simulations": [
                    reporting.simulation(c.record, c.context)
                    for c in uow.scientific.computations(
                        research_id=r.id, operation=SIMULATE, limit=100
                    )
                ],
                # linked engineering analyses: model analyses, never evidence for a claim
                "engineering_analyses": [
                    {
                        "analysis_id": a.id,
                        "name": a.name,
                        "domain": a.domain,
                        "status": a.status,
                        "verification_status": a.verification_status,
                        "execution_id": a.execution_id,
                        "created_at": a.created_at.isoformat(),
                        "feasibility": "engineering_feasibility_not_established",
                    }
                    for a in uow.engineering.analyses(research_id=r.id, limit=100)
                ],
                # linked programming records: static analyses, never evidence for a claim
                "programming_records": [
                    {
                        "record_id": p.id,
                        "kind": p.kind,
                        "name": p.name,
                        "status": p.status,
                        "execution_id": p.execution_id,
                        "created_at": p.created_at.isoformat(),
                        "executed": False,
                    }
                    for p in uow.programming.records(research_id=r.id, limit=100)
                ],
                # linked discovery projects: hypotheses and gaps, never evidence
                "discovery_projects": [
                    {
                        "discovery_id": d.id,
                        "name": d.name,
                        "domain": d.domain,
                        "execution_id": d.execution_id,
                        "updated_at": d.updated_at.isoformat(),
                        "hypotheses_are_findings": False,
                    }
                    for d in uow.discovery.projects(research_id=r.id, limit=100)
                ],
            }

    def get_run(self, run_id: str) -> dict[str, Any]:
        with self.store.read() as uow:
            run = uow.research.get_research_run(run_id)
            if run is None:
                raise ResearchError("not_found", "run not found", 404)
            rep = uow.research.get_report(run_id)
            return {
                "run": run.model_dump(mode="json"),
                "stages": [s.model_dump(mode="json") for s in uow.research.stages(run_id)],
                "evidence": [e.model_dump(mode="json") for e in uow.research.evidence(run_id)],
                "claims": [
                    c.model_dump(mode="json") for c in uow.research.items("research_claim", run_id)
                ],
                "contradictions": [
                    c.model_dump(mode="json")
                    for c in uow.research.items("research_contradiction", run_id)
                ],
                "hypotheses": [
                    h.model_dump(mode="json")
                    for h in uow.research.items("research_hypothesis", run_id)
                ],
                "report": rep.model_dump(mode="json") if rep else None,
            }

    # ---- calculations (Day 13) -----------------------------------------------------------

    async def compute(
        self,
        research_id: str,
        tool_id: str,
        arguments: dict[str, Any],
        *,
        actor: str,
        purpose: str,
        inputs_from: list[str] | None = None,
    ) -> dict[str, Any]:
        """Run a ``math.*``/``science.*`` tool for this research and link the computation.

        The call goes through the tool service, so Guardian decides it like any other tool
        call. ``inputs_from`` names the evidence items the inputs were taken from; without it
        the inputs are recorded as user-provided. A calculation is kept apart from evidence,
        findings and hypotheses: it checks a calculation on stated inputs and cannot establish
        that those inputs are true.
        """
        self._user(actor)
        if self.tools is None:
            raise ResearchError("unavailable", "the tool service is not configured", 503)
        if not tool_id.startswith(("math.", "science.")):
            raise ResearchError("invalid", "only math.* and science.* tools can be linked")
        purpose = purpose.strip()[:300]
        if not purpose:
            raise ResearchError("invalid", "state the purpose of the calculation")
        inputs = list(dict.fromkeys(inputs_from or []))[:50]
        with self.store.read() as uow:
            if uow.research.get_research(research_id) is None:
                raise ResearchError("not_found", "research not found", 404)
            known = {
                e.id
                for run in uow.research.research_runs(research_id)
                for e in uow.research.evidence(run.id)
            }
        unknown = [i for i in inputs if i not in known]
        if unknown:
            raise ResearchError("invalid", f"not evidence of this research: {unknown[:5]}")
        rec = await self.tools.submit(
            tool_id,
            arguments,
            actor=actor,
            origin={"research_id": research_id, "purpose": purpose},
        )
        out = (rec.result or {}).get("output") or {}
        cid = out.get("computation_id") or (rec.error or {}).get("computation_id")
        if cid:
            context = {
                "purpose": purpose,
                "inputs": {"evidence_ids": inputs} if inputs else "user_provided",
                "execution_id": rec.id,
                "linked_by": actor,
                "linked_at": self._clock().isoformat(),
            }
            with self.store.transaction() as uow:
                uow.scientific.update_computation_context(
                    str(cid), research_id=research_id, context=context
                )
        return {
            "execution": {
                "id": rec.id,
                "status": rec.status,
                "approval_id": rec.approval_id,
                "error": rec.error or None,
            },
            "computation_id": cid,
            "calculation": next(
                (c for c in self.calculations(research_id) if c["computation_id"] == cid), None
            ),
            "simulation": next(
                (c for c in self.simulations(research_id) if c["simulation_id"] == cid), None
            ),
        }

    def calculations(self, research_id: str) -> list[dict[str, Any]]:
        """The computations (not simulations) linked to this research, newest first."""
        with self.store.read() as uow:
            rows = uow.scientific.computations(research_id=research_id, limit=100)
        return [reporting.calculation(r.record, r.context) for r in rows if r.operation != SIMULATE]

    def simulations(self, research_id: str) -> list[dict[str, Any]]:
        """The simulations linked to this research, newest first, in report form."""
        with self.store.read() as uow:
            rows = uow.scientific.computations(
                research_id=research_id, operation=SIMULATE, limit=100
            )
        return [reporting.simulation(r.record, r.context) for r in rows]

    def engineering_analyses(self, research_id: str) -> list[dict[str, Any]]:
        """The engineering analyses linked to this research, newest first, in report form."""
        with self.store.read() as uow:
            rows = uow.engineering.analyses(research_id=research_id, limit=20)
        return [
            reporting.engineering(
                r.record, execution_id=r.execution_id, created_at=r.created_at.isoformat()
            )
            for r in rows
        ]

    def programming_records(self, research_id: str) -> list[dict[str, Any]]:
        """The programming records linked to this research, newest first, in report form."""
        with self.store.read() as uow:
            rows = uow.programming.records(research_id=research_id, limit=20)
        return [reporting.programming(r) for r in rows]

    def discovery_projects(self, research_id: str) -> list[dict[str, Any]]:
        """The discovery projects linked to this research, most recent first, in report form."""
        with self.store.read() as uow:
            rows = uow.discovery.projects(research_id=research_id, limit=20)
        return [reporting.discovery(r) for r in rows]

    SOURCE_TEXT_WINDOW = 20000

    def source(self, source_id: str, *, around: int | None = None) -> dict[str, Any]:
        """A source with (a window of) its retrieved text. ``around`` centres the window near a
        character offset (an evidence location) so long documents can be inspected anywhere;
        ``text_offset`` says where the returned text starts in the full document."""
        with self.store.read() as uow:
            s = uow.research.get_source(source_id)
            if s is None:
                raise ResearchError("not_found", "source not found", 404)
            d = uow.research.get_document(source_id)
        out = s.model_dump(mode="json")
        if d is None:
            out["document"] = None
            return out
        w = self.SOURCE_TEXT_WINDOW
        start = 0
        if around is not None and len(d.text) > w:
            start = max(0, min(around - w // 10, len(d.text) - w))
        out["document"] = {
            **d.model_dump(mode="json", exclude={"text"}),
            "text": d.text[start : start + w],
            "text_offset": start,
            "text_chars": len(d.text),
        }
        return out

    def pending_executions(self, research_id: str) -> dict[str, str]:
        """Tool executions of this research that wait for approval: execution id -> approval
        id. Used by the API to resolve approvals through Guardian's existing mechanism."""
        out: dict[str, str] = {}
        with self.store.read() as uow:
            for s in uow.research.sources([research_id]):
                if s.status == "awaiting_approval" and s.execution_id:
                    out[s.execution_id] = str(s.body.get("approval_id") or "")
            runs = list(uow.research.research_runs(research_id))
            stages = uow.research.stages(runs[-1].id) if runs else []
        for st in stages:
            if st.stage == "discover":
                for d in st.output.get("providers", []):
                    if d.get("status") == "awaiting_approval" and d.get("execution_id"):
                        out[d["execution_id"]] = str(d.get("approval_id") or "")
        # The stage and source records are snapshots taken when the run ended; an execution
        # approved, denied or expired since then is no longer pending. The tool execution
        # record is the authority.
        with self.store.read() as uow:
            for eid in list(out):
                rec = uow.tools.get_execution(eid)
                if rec is None or rec.status != "awaiting_approval":
                    del out[eid]
        return out

    # ---- internals ----------------------------------------------------------------------

    @staticmethod
    def _user(actor: str) -> None:
        if not actor.startswith("user:"):
            raise ResearchError("forbidden", "only the user can start or change research", 403)

    def _full_text_relevance(
        self,
        spec: ResearchSpec,
        research: ResearchProjectRow,
        usable: list[tuple[ResearchSourceRow, ResearchDocumentRow]],
    ) -> tuple[list[tuple[ResearchSourceRow, ResearchDocumentRow]], list[dict[str, Any]]]:
        """Score retrieved sources again with their text. Only directly relevant and related
        background sources stay in the evidence collection; the others are reported."""
        kept: list[tuple[ResearchSourceRow, ResearchDocumentRow]] = []
        excluded: list[dict[str, Any]] = []
        now = datetime.now(UTC)
        for src, doc in usable:
            meta = src.body.get("provider_metadata") or {}
            text = (doc.body.get("normalized") or {}).get("text") or doc.text
            abstract = meta.get("abstract") or src.body.get("snippet") or text[:3000]
            rel = relevance.score(spec, src.title, abstract, text)
            body = {
                **src.body,
                "relevance": {
                    **(src.body.get("relevance") or {}),
                    "full_text": rel,
                    "current": rel,
                },
            }
            src = src.model_copy(update={"body": body})
            if src.research_id == research.id:
                with self.store.transaction() as uow:
                    uow.research.update_source(src.model_copy(update={"updated_at": now}))
            if rel["class"] in relevance.SELECTABLE:
                kept.append((src, doc))
            else:
                excluded.append(
                    {
                        "source_id": src.id,
                        "ref": src.ref,
                        "title": src.title,
                        "relevance": rel,
                        "stage": "full text (after retrieval)",
                    }
                )
        return kept, excluded

    def _stage(
        self,
        run: ResearchRunRow,
        name: str,
        status: str,
        output: dict[str, Any],
        started: datetime,
        note: str | None = None,
    ) -> dict[str, Any]:
        if note:
            output = {**output, "note": note}
        row = ResearchStageRow(
            run_id=run.id,
            stage=name,
            seq=STAGES.index(name) + 1,
            status=status,
            output=output,
            started_at=started,
            finished_at=self._clock(),
        )
        with self.store.transaction() as uow:
            uow.research.put_stage(row)
        return {"status": status, "note": note}

    async def _execute(
        self,
        research: ResearchProjectRow,
        run: ResearchRunRow,
        prior_spec: dict[str, Any] | None,
        opts: dict[str, Any],
    ) -> None:
        st: dict[str, dict[str, Any]] = {}
        t = self._clock
        # 1-5: understanding, scope, sub-questions, plan (rules). Continuations reuse the
        # first run's specification verbatim: the objective never changes silently.
        s0 = t()
        st["receive"] = self._stage(
            run,
            "receive",
            "completed",
            {
                "original_question": research.question,
                "content_trust": content.summary(research.question),
                "continuation": prior_spec is not None,
                "project_knowledge": self._project_knowledge(research),
            },
            s0,
        )
        s0 = t()
        if prior_spec is not None:
            spec = ResearchSpec.model_validate(prior_spec)
            note = "specification reused from the first run (unchanged)"
        else:
            spec = question.understand(research.question)
            note = None
            own = content.direct_text(research.question).strip()
            if not own or opts.get("foreign"):
                note = "the question is not the asker's own words, so no model translates it"
            elif spec.language in ("ar", "mixed"):
                try:
                    said = await translate(
                        self.router, spec.question, privacy=research.privacy, actor=opts["actor"]
                    )
                    spec = question.in_english(spec, said)
                    note = f"searched in English as: {said}"
                except InterpretError as exc:
                    note = (
                        "no English version of the question could be made "
                        f"({exc.code}), so English papers are hardly found; ask in English"
                    )
        blocking = [m for m in spec.missing_information if m.blocking]
        st["understand"] = self._stage(
            run,
            "understand",
            "partial" if blocking else "completed",
            {"spec": spec.model_dump(exclude={"subquestions", "scope"})},
            s0,
            note,
        )
        s0 = t()
        if spec.scope is None or opts.get("max_sources"):
            spec = spec.model_copy(
                update={"scope": scoping.scope(spec, max_sources=opts.get("max_sources"))}
            )
        assert spec.scope is not None
        st["scope"] = self._stage(run, "scope", "completed", spec.scope.model_dump(), s0)
        s0 = t()
        if not spec.subquestions:
            spec = spec.model_copy(update={"subquestions": scoping.subquestions(spec)})
        st["subquestions"] = self._stage(
            run,
            "subquestions",
            "completed",
            {
                "subquestions": [s.model_dump() for s in spec.subquestions],
                "question_kept": spec.original_question,
            },
            s0,
        )
        with self.store.transaction() as uow:
            cur = uow.research.get_research_run(run.id)
            assert cur is not None
            run = cur.model_copy(update={"spec": spec.model_dump(mode="json")})
            uow.research.update_research_run(run)
        s0 = t()
        st["plan"] = self._stage(run, "plan", "completed", plan.plan(spec), s0)

        # 6-7: source categories and discovery
        ctx = DiscoveryContext(self.store, self.tools, research, run.id, spec)
        s0 = t()
        avail: dict[str, dict[str, Any]] = {}
        for p in self.providers:
            ok, why = p.availability(ctx)
            avail[p.name] = {"available": ok, "reason": why, "category": p.category}
        cats = plan.source_categories(spec, avail)
        st["source_categories"] = self._stage(
            run, "source_categories", "completed", {"categories": cats}, s0
        )
        s0 = t()
        found: list[SourceCandidate] = []
        results: list[Discovery] = []
        for p in self.providers:
            if not avail[p.name]["available"]:
                results.append(Discovery(p.name, "unavailable", detail=avail[p.name]["reason"]))
                continue
            try:
                d = await p.discover(ctx)
            except Exception as exc:
                d = Discovery(
                    p.name,
                    "failed",
                    detail=f"{getattr(exc, 'code', '')} "
                    f"{type(exc).__name__}: {str(exc)[:200]}".strip(),
                )
            results.append(d)
            found.extend(d.candidates)
        unavailable = [
            {"provider": d.provider, "reason": d.detail}
            for d in results
            if d.status == "unavailable"
        ]
        waiting = [d for d in results if d.status == "awaiting_approval"]
        dstatus = (
            "blocked"
            if waiting and not found
            else "partial"
            if waiting or any(d.status in ("failed", "refused") for d in results)
            else "completed"
            if found
            else "unavailable"
        )
        st["discover"] = self._stage(
            run,
            "discover",
            dstatus,
            {
                "providers": [
                    {
                        "provider": d.provider,
                        "status": d.status,
                        "detail": d.detail,
                        "execution_id": d.execution_id,
                        "approval_id": d.approval_id,
                        "candidates": len(d.candidates),
                    }
                    for d in results
                ],
                "candidates": [
                    {
                        "kind": c.kind,
                        "ref": c.ref,
                        "title": c.title,
                        "provider": c.provider,
                        "rank": c.rank,
                    }
                    for c in found[:50]
                ],
            },
            s0,
            None if found else "no source candidates were found",
        )

        # 8: acquisition (through tools; approvals may be pending)
        sc = spec.scope
        assert sc is not None
        s0 = t()
        acq = await acquisition.acquire(ctx, found, limit=sc.max_sources, clock=t)
        with self.store.read() as uow:
            pool_ids = [research.id]
            rows = {s.id: s for s in uow.research.sources(pool_ids)}
            for sid in acq.reused:
                if sid not in rows:
                    shared = uow.research.get_source(sid)
                    if shared is not None:
                        rows[sid] = shared
            docs = {sid: uow.research.get_document(sid) for sid in rows}
        usable = [
            (rows[sid], d)
            for sid, d in docs.items()
            if d is not None
            and rows[sid].status == "acquired"
            and (rows[sid].research_id == research.id or sid in acq.reused)
        ]
        usable, excluded_ft = await asyncio.to_thread(
            self._full_text_relevance, spec, research, usable
        )
        astatus = (
            "completed"
            if usable and not acq.pending and not acq.failed
            else "blocked"
            if acq.pending and not usable
            else "partial"
            if usable
            else "unavailable"
        )
        st["acquire"] = self._stage(
            run,
            "acquire",
            astatus,
            {
                "acquired": [s.id for s, _ in usable],
                "reused": acq.reused,
                "pending": acq.pending,
                "failed": acq.failed,
                "skipped": acq.skipped,
                "excluded": acq.excluded,
                "excluded_after_full_text": excluded_ft,
                "selection_rule": "directly relevant first, then related background; weakly "
                "related and irrelevant candidates are not retrieved (see research.relevance)",
                "documents": [
                    {
                        "source_id": s.id,
                        "ref": s.ref,
                        "format": d.format,
                        "extraction": d.status,
                        "warnings": d.body.get("warnings", []),
                        "sha256": s.content_sha256,
                        "retrieved_at": s.retrieved_at.isoformat() if s.retrieved_at else None,
                        "trust": s.trust,
                    }
                    for s, d in usable
                ],
            },
            s0,
            "; ".join(
                n
                for n in (
                    None if usable else "no source content is available",
                    f"{len(acq.skipped)} candidate(s) skipped: host not in the strict web allowlist"
                    if acq.skipped
                    else None,
                )
                if n
            )
            or None,
        )

        # 9-10: extraction and classification
        s0 = t()
        # beside the event loop: papers are long and their text is not ours
        evidence = await asyncio.to_thread(extract, spec, run.id, usable)
        figure, from_values = await asyncio.to_thread(synthesis.values, spec, usable, evidence)
        evidence += from_values
        st["extract"] = self._stage(
            run,
            "extract",
            "completed" if evidence else "partial" if usable else "unavailable",
            {
                "evidence_items": len(evidence),
                "values": len(figure["rows"]) if figure else 0,
                "by_source": {
                    s.id: sum(1 for e in evidence if e.source_id == s.id) for s, _ in usable
                },
                "method": "sentences matched to sub-question terms; excerpts are verbatim",
            },
            s0,
            None
            if evidence
            else "no relevant passage was found"
            if usable
            else "nothing to extract",
        )
        s0 = t()
        q_by_source = {s.id: quality.assess(s, d) for s, d in usable}
        origins = {s.id: synthesis.work_of(s) for s, _ in usable}
        st["classify"] = self._stage(
            run,
            "classify",
            "completed" if evidence else "skipped",
            {
                "evidence_types": _count(e.evidence_type for e in evidence),
                "source_quality": {sid: {"tier": q["tier"]} for sid, q in q_by_source.items()},
                "tier_rule": "see source quality criteria",
            },
            s0,
        )

        # agents: responsibilities and an optional review by the agent network
        s0 = t()
        agent_review = await self._agents(research, run, spec, evidence, usable, opts)
        st["agents"] = self._stage(
            run,
            "agents",
            agent_review.pop("_status"),
            {"responsibilities": ROLES, **agent_review},
            s0,
            agent_review.get("note"),
        )

        # 11-12: comparison and contradictions
        s0 = t()
        comparisons = compare.compare(evidence, origins)
        evidence = compare.apply_verification(evidence, comparisons)
        claims = compare.claims(evidence)
        corroboration: dict[str, set[str]] = {}
        for e in evidence:
            for other in e.related.get("agrees_with", []):
                corroboration.setdefault(e.source_id, set()).add(other)
        for sid, q in q_by_source.items():
            n = len({ev.source_id for ev in evidence if ev.id in corroboration.get(sid, set())})
            q["criteria"]["independent_corroboration"] = {
                "value": f"{n} independent source(s) agree on at least one finding",
                "basis": "comparison stage (same direction, different origin)",
            }
        st["compare"] = self._stage(
            run,
            "compare",
            "completed" if comparisons else "skipped",
            {
                "comparisons": comparisons[:200],
                "relations": _count(c["relation"] for c in comparisons),
                "claims": len(claims),
            },
            s0,
            None if comparisons else "fewer than two sources address the same topic",
        )
        s0 = t()
        contradictions = compare.contradictions(comparisons)
        st["contradictions"] = self._stage(
            run, "contradictions", "completed", {"contradictions": contradictions}, s0
        )

        # interpretation by a model (optional)
        s0 = t()
        interpretation = None
        if opts["mode"] == "model":
            try:
                interpretation = await interpret(
                    self.router, spec.question, evidence, privacy=research.privacy
                )
                st["interpret"] = self._stage(run, "interpret", "completed", interpretation, s0)
            except InterpretError as exc:
                status = (
                    "unavailable"
                    if exc.code in ("no_model", "no_eligible_model", "no_evidence")
                    else "refused"
                    if exc.code == "guardian_refused"
                    else "failed"
                )
                st["interpret"] = self._stage(
                    run,
                    "interpret",
                    status,
                    {"error": {"code": exc.code, "message": str(exc)[:300]}},
                    s0,
                    "rules output kept; no model statement used",
                )
        else:
            st["interpret"] = self._stage(
                run,
                "interpret",
                "skipped",
                {},
                s0,
                "rules mode (model interpretation not selected)",
            )

        # 13-14: gaps and hypotheses
        pending_list: list[dict[str, Any]] = [
            *acq.pending,
            *(
                {
                    "source_id": None,
                    "ref": f"search via {d.provider}",
                    "execution_id": d.execution_id,
                    "approval_id": d.approval_id,
                }
                for d in waiting
            ),
        ]
        coverage = {
            "providers": [{"provider": n, **a} for n, a in avail.items()],
            "unavailable_providers": unavailable,
            "pending": pending_list,
            "partial_sources": [s.id for s, d in usable if d.status != "complete"],
            "excluded_candidates": [
                {
                    "ref": x["ref"],
                    "title": x.get("title"),
                    "class": (x.get("relevance") or {}).get("class"),
                    "score": (x.get("relevance") or {}).get("score"),
                    "reason": (x.get("relevance") or {}).get("reason"),
                    "stage": x.get("stage", "selection (title and abstract)"),
                }
                for x in [*acq.excluded, *excluded_ft]
            ],
        }
        s0 = t()
        gap_list = gaps.gaps(spec, evidence, claims, contradictions, coverage)
        st["gaps"] = self._stage(run, "gaps", "completed", {"gaps": gap_list}, s0)
        s0 = t()
        hyp = hypotheses.hypotheses(evidence, contradictions, gap_list)
        st["hypotheses"] = self._stage(
            run,
            "hypotheses",
            "completed" if hyp else "skipped",
            {"hypotheses": hyp},
            s0,
            None if hyp else "no hypothesis is justified by the collected evidence",
        )

        # persist evidence, claims, contradictions, hypotheses, citations
        now = t()
        src_map: dict[str, tuple[ResearchSourceRow, ResearchDocumentRow | None]] = {
            s.id: (s, d) for s, d in usable
        }
        with self.store.transaction() as uow:
            existing = {c.source_id: c.label for c in uow.research.citations(research.id)}
        labels = reporting.assign_citations(evidence, src_map, existing)
        with self.store.transaction() as uow:
            for e in evidence:
                uow.research.insert_evidence(
                    ResearchEvidenceRow(
                        id=e.id,
                        research_id=research.id,
                        run_id=run.id,
                        source_id=e.source_id,
                        evidence_type=e.evidence_type,
                        verification_status=e.verification_status,
                        trust=e.trust,
                        body=e.model_dump(mode="json"),
                        created_at=now,
                        updated_at=now,
                    )
                )
            for table, items in (
                ("research_claim", claims),
                ("research_contradiction", contradictions),
                ("research_hypothesis", hyp),
            ):
                for it in items:
                    uow.research.insert_item(
                        table,
                        ResearchItemRow(
                            id=it["id"],
                            research_id=research.id,
                            run_id=run.id,
                            status=str(it["status"]),
                            body=it,
                            created_at=now,
                        ),
                    )
            for sid, label in labels.items():
                uow.research.put_citation(
                    ResearchCitationRow(
                        id=uuid.uuid4().hex,
                        research_id=research.id,
                        source_id=sid,
                        label=label,
                        body=reporting.reference(src_map[sid][0], label),
                        created_at=now,
                    )
                )
            for sid, q in q_by_source.items():
                s = src_map[sid][0]
                if s.research_id == research.id:
                    uow.research.update_source(
                        s.model_copy(update={"body": {**s.body, "quality": q}, "updated_at": now})
                    )

        # 15-16: report and traceability
        s0 = t()
        review = None if agent_review.get("agent_run_id") is None else agent_review
        rep = reporting.build(
            spec,
            stages=st,
            sources=src_map,
            quality=q_by_source,
            evidence=evidence,
            claims=claims,
            comparisons=comparisons,
            contradictions=contradictions,
            gaps=gap_list,
            hypotheses=hyp,
            citations=labels,
            coverage=coverage,
            interpretation=interpretation,
            agent_review=review,
            calculations=self.calculations(research.id),
            simulations=self.simulations(research.id),
            engineering=self.engineering_analyses(research.id),
            programming=self.programming_records(research.id),
            discovery=self.discovery_projects(research.id),
            answer=synthesis.answer(spec, figure, claims, evidence, src_map, labels),
        )
        st["report"] = self._stage(
            run,
            "report",
            "completed" if rep.completeness["complete"] else "partial",
            {"title": rep.title, "completeness": rep.completeness},
            s0,
        )
        s0 = t()
        trace = reporting.traceability(rep, {e.id: e for e in evidence}, src_map, labels)
        st["traceability"] = self._stage(
            run, "traceability", "completed" if trace["traceable"] else "failed", trace, s0
        )
        with self.store.transaction() as uow:
            uow.research.put_report(
                ResearchReportRow(
                    run_id=run.id,
                    status="complete" if rep.completeness["complete"] else "incomplete",
                    body={**rep.model_dump(mode="json"), "traceability": trace},
                    markdown=reporting.markdown(rep, trace),
                    created_at=t(),
                )
            )

        # memory: research outcome for this project; findings and hypotheses as candidates
        s0 = t()
        st["memory"] = self._memory(research, run, spec, rep, s0)

        pending = bool(coverage["pending"])
        failed = not trace["traceable"]
        status = (
            "failed"
            if failed
            else "awaiting_approval"
            if pending
            else "completed"
            if rep.completeness["complete"]
            else "completed_with_gaps"
        )
        summary = {
            **run.summary,
            "stages": {k: v["status"] for k, v in st.items()},
            "sources_acquired": len(usable),
            "evidence_items": len(evidence),
            "contradictions": len(contradictions),
            "hypotheses": len(hyp),
            "gaps": len(gap_list),
            "pending_approvals": len(pending_list),
            "unavailable_providers": [p["provider"] for p in unavailable],
            "traceable": trace["traceable"],
        }
        end = t()
        with self.store.transaction() as uow:
            cur = uow.research.get_research_run(run.id)
            assert cur is not None
            uow.research.update_research_run(
                cur.model_copy(
                    update={
                        "status": status,
                        "summary": summary,
                        "finished_at": end,
                        "updated_at": end,
                    }
                )
            )
            r = uow.research.get_research(research.id)
            assert r is not None
            uow.research.update_research(r.model_copy(update={"status": status, "updated_at": end}))

    async def _agents(
        self,
        research: ResearchProjectRow,
        run: ResearchRunRow,
        spec: ResearchSpec,
        evidence: list[Evidence],
        usable: list[tuple[ResearchSourceRow, ResearchDocumentRow]],
        opts: dict[str, Any],
    ) -> dict[str, Any]:
        # specialists chosen for this research; the Coordinator always adds its verifier
        chosen = ["scientific"]
        if any(e.quantities for e in evidence):
            chosen.append("mathematics")
        if any(d.format == "csv" for _, d in usable):
            chosen.append("data_analysis")
        base: dict[str, Any] = {"agents": [*chosen, "verification"], "agent_run_id": None}
        if not opts.get("agents"):
            return {**base, "_status": "skipped", "note": "agent review not selected"}
        if self.coordinator is None:
            return {**base, "_status": "unavailable", "note": "the agent network is not configured"}
        if not evidence:
            return {**base, "_status": "skipped", "note": "no evidence to review"}
        digest = "\n".join(
            f"[{e.id[:8]}] ({e.evidence_type}) " + _scrub(e.claim[:300]) for e in evidence[:25]
        )
        objective = (
            f"Review the evidence collected for this research question: "
            f"{spec.question}\n<document>\n{digest}\n</document>"
        )
        try:
            agent_run = await self.coordinator.run(
                objective,
                actor="user:owner",
                project_id=research.project_id,
                privacy=research.privacy,
                execution="model" if opts["mode"] == "model" else "rules",
                agents=chosen,
            )
            view = self.coordinator.get(agent_run.id)
        except Exception as exc:
            return {
                **base,
                "_status": "failed",
                "note": f"agent review failed: {getattr(exc, 'code', type(exc).__name__)}",
            }
        rep = view["run"].get("report") or {}
        statuses = {a["agent_id"]: a["status"] for a in view["assignments"]}
        ok = view["run"]["status"] in ("completed", "completed_with_issues")
        return {
            **base,
            "_status": "completed" if ok else "partial",
            "agent_run_id": agent_run.id,
            "agent_run_status": view["run"]["status"],
            "assignments": statuses,
            "consolidation": {
                k: rep.get(k) for k in ("status", "contradictions", "verification") if k in rep
            },
            "note": "agent results are consolidated by the Coordinator without consensus",
        }

    def _project_knowledge(self, research: ResearchProjectRow) -> dict[str, Any]:
        """Memories of this project relevant to the question: context for the user, never
        evidence (they are not cited and do not enter comparison)."""
        if self.memory is None or research.project_id is None:
            reason = "no project" if self.memory is not None else "memory is not configured"
            return {"status": "skipped", "items": [], "reason": reason}
        from vector.memory.models import MemoryQuery

        try:
            found = self.memory.search(
                MemoryQuery(
                    text=research.question,
                    project_id=research.project_id,
                    project_only=True,
                    max_privacy=research.privacy,
                    limit=10,
                )
            )
        except Exception as exc:
            return {"status": "failed", "items": [], "reason": type(exc).__name__}
        return {
            "status": "completed",
            "use": "context only; memories are not evidence and are not cited",
            "items": [
                {"id": m.id, "kind": m.kind, "epistemic": m.epistemic, "content": m.content[:300]}
                for m in found
            ],
        }

    def _memory(
        self,
        research: ResearchProjectRow,
        run: ResearchRunRow,
        spec: ResearchSpec,
        rep: Any,
        started: datetime,
    ) -> dict[str, Any]:
        if self.memory is None:
            return self._stage(
                run, "memory", "unavailable", {}, started, "memory is not configured"
            )
        outcome = (
            f"run {run.seq}: {rep.completeness['sources_used']} source(s) used, "
            f"{rep.completeness['evidence_items']} evidence item(s), "
            f"{len(rep.contradictions)} contradiction(s), {len(rep.research_gaps)} "
            f"gap(s), {len(rep.hypotheses)} hypothesis(es); "
            f"{'complete' if rep.completeness['complete'] else 'incomplete'}. "
            f"Stored as research {research.id}."
        )
        findings = [
            f"{f['statement'][:250]} {' '.join(f['citations'])}"
            for f in rep.findings
            if f["status"] == "corroborated"
        ][:3]
        hyps = [h["statement"] for h in rep.hypotheses][:3]
        try:
            report = self.memory.observe_research(
                SourceRef(
                    source_kind="research",  # task_id is a core-task reference; the
                    # research id is recorded in the outcome text instead
                    project_id=research.project_id,
                    privacy=research.privacy,
                ),
                question=spec.question,
                outcome=outcome,
                findings=findings,
                hypotheses=hyps,
            )
        except Exception as exc:
            return self._stage(run, "memory", "failed", {"error": type(exc).__name__}, started)
        stored = report.as_dict() if hasattr(report, "as_dict") else {}
        return self._stage(
            run,
            "memory",
            "completed",
            {
                "stored": stored,
                "policy": "outcome stored as a system record for this project; findings and "
                "hypotheses stored only as candidates the user must confirm",
            },
            started,
        )


def _count(items: Any) -> dict[str, int]:
    out: dict[str, int] = {}
    for i in items:
        out[i] = out.get(i, 0) + 1
    return out


def _scrub(text: str) -> str:
    """Evidence handed to agents carries no URLs or file names, so no agent turns quoted
    material into a tool proposal."""
    text = re.sub(r"https?://\S+", "[url]", text)
    return re.sub(r"\S+\.(?:pdf|docx|csv|txt|md)\b", "[file]", text, flags=re.I)
