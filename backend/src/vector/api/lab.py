"""REST routes of the virtual laboratory beyond running its tools (docs/lab.md).

``POST /lab/{tool}`` comes from ``api.calculations``. Here: long experiments in the background,
deleting an investigation, and what the computer has left for calculations. A background job runs
the same tool through the tool service, so Guardian decides it like any other call.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import time
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from vector.api.data import Ctx
from vector.api.free_text import guard_arguments
from vector.api.safety_gate import guard
from vector.inquiry import cost, record, report
from vector.jobs import TERMINAL, JobError, Worker
from vector.kernel.hardware import detect
from vector.tools import ToolError
from vector.tools.lab import ARGS, BenchArgs, Lab

KIND = "lab.run"
OWNER = "user:owner"
#: waiting and running experiments at once; each one uses a processor fully
MOST = 20
#: characters of the arguments of one waiting experiment
MOST_ARGS = 64_000


class JobBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool: Literal["study", "benchmarks", "investigate"]
    args: dict[str, Any] = {}


class Measured(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    id: str = Field(min_length=1, max_length=40)
    what: str = Field(min_length=1, max_length=200)
    value: float
    unit: str = Field(default="", max_length=40)
    sd: float | None = Field(default=None, ge=0)
    how: str = Field(min_length=3, max_length=1000)
    dataset: str = Field(default="", max_length=200)


def register(worker: Worker, service: Any) -> None:
    """Let the gateway's worker run experiments; the job keeps only the execution id."""

    async def run(job: Any) -> dict[str, Any]:
        while True:
            try:
                return await once(job)
            except JobError as exc:
                if exc.code != "busy":  # an experiment in the foreground is running: wait for it
                    raise
            await asyncio.sleep(2)

    async def once(job: Any) -> dict[str, Any]:
        work = asyncio.ensure_future(
            service.submit(
                job.payload["tool"], job.payload["args"], actor=OWNER, origin={"job": job.id}
            )
        )
        try:
            rec = await asyncio.shield(work)
        except ToolError as exc:
            raise JobError(exc.code, exc.message) from exc
        except asyncio.CancelledError:
            # stopping the job must stop the experiment, not only the waiting for it
            for r in service.history(statuses=["running", "proposed"], tool_id=job.payload["tool"]):
                if r.origin.get("job") == job.id:
                    with contextlib.suppress(ToolError):
                        service.cancel(r.id, by=OWNER)
            with contextlib.suppress(Exception):
                await asyncio.wait_for(work, 5)
            raise
        if rec.status != "completed":
            why = (rec.error or {}).get("message") or rec.status.replace("_", " ")
            raise JobError(str((rec.error or {}).get("code") or rec.status), str(why))
        return {"execution": rec.id}

    worker.register(KIND, run, alone=True)


def _estimate(tool: str, args: Any) -> float:
    if isinstance(args, BenchArgs):
        return 30.0 if args.slow else 5.0
    return float(getattr(args, "seconds", 60.0)) if getattr(args, "tool", None) else 5.0


def _brief(job: Any) -> dict[str, Any]:
    p = job.payload
    return {
        "id": job.id, "tool": p["tool"], "status": job.status, "priority": job.priority,
        "estimate_s": p.get("estimate_s"), "created_at": job.created_at.isoformat(),
        "seconds": (job.finished_at - job.started_at).total_seconds()
        if job.finished_at and job.started_at else None,
        "error": job.error or None, "execution": (job.result or {}).get("execution"),
    }  # fmt: skip


def _gone(what: str) -> HTTPException:
    return HTTPException(404, {"code": "not_found", "message": f"no such {what}"})


def build_router(api_prefix: str, deps: list[Any], lab: Lab) -> APIRouter:
    router = APIRouter(prefix=f"{api_prefix}/lab", dependencies=deps)

    @router.post("/jobs", status_code=202)
    async def start(body: JobBody, c: Ctx) -> dict[str, Any]:
        if not c.settings.tools_enabled:
            raise HTTPException(
                403, {"code": "tools_disabled", "message": "tools are disabled in this profile"}
            )
        try:
            args = ARGS[body.tool].model_validate(body.args)
        except ValidationError as exc:
            errors = exc.errors(include_url=False, include_input=False, include_context=False)
            raise HTTPException(422, errors[:20]) from exc
        given = args.model_dump(exclude_unset=True, exclude_none=True)
        if len(json.dumps(given)) > MOST_ARGS:
            raise HTTPException(422, {"code": "too_large", "message": "the experiment is too long"})
        await guard_arguments(c, given, f"lab.{body.tool}")
        if len(c.jobs.jobs(statuses=["queued", "running"], kinds=[KIND], limit=MOST)) >= MOST:
            raise HTTPException(429, {"code": "busy", "message": "too many experiments wait"})
        needs = _estimate(body.tool, args)
        job, _ = c.jobs.enqueue(
            KIND,
            {
                "tool": f"lab.{body.tool}",
                "args": given,
                "estimate_s": needs,
            },
            priority=cost.priority(needs),
        )
        return _brief(job)

    @router.get("/jobs")
    def jobs(c: Ctx) -> dict[str, Any]:
        return {"jobs": [_brief(j) for j in c.jobs.jobs(kinds=[KIND], limit=30)]}

    @router.get("/jobs/{job_id}")
    def job(job_id: str, c: Ctx) -> dict[str, Any]:
        row = c.jobs.get(job_id)
        if row is None or row.kind != KIND:
            raise _gone("experiment")
        out = _brief(row)
        if out["execution"]:
            with contextlib.suppress(ToolError):
                rec = c.tools.get_record(out["execution"])
                out["output"] = (rec.result or {}).get("output")
        return out

    @router.delete("/jobs/{job_id}")
    async def stop(job_id: str, c: Ctx) -> dict[str, Any]:
        row = c.jobs.get(job_id)
        if row is None or row.kind != KIND:
            raise _gone("experiment")
        if row.status not in TERMINAL:
            c.jobs.cancel(job_id)
            task = c.worker.running.get(job_id) if c.worker else None
            if task is not None:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await asyncio.wait_for(asyncio.shield(task), 5)
            c.guardian.audit.append(OWNER, "lab.job.cancel", "ok", {"job": job_id})
        return _brief(c.jobs.get(job_id))

    @router.post("/measurements", status_code=201)
    def measure(body: Measured, c: Ctx) -> dict[str, Any]:
        """The owner's own measurement. No tool does this, so no model can."""
        guard(c, body.model_dump(), "lab.measurement")
        try:
            state, kept = lab.store.change(
                body.id,
                lambda s: record.measure(
                    s, body.what, body.value, body.unit, body.how, sd=body.sd, dataset=body.dataset
                ),
            )
        except ValueError as exc:
            raise HTTPException(422, {"code": "invalid", "message": str(exc)}) from exc
        c.guardian.audit.append(
            OWNER, "lab.measurement", "ok", {"investigation": body.id, "measurement": kept["id"]}
        )
        return {"id": body.id, "state": state, "standing": record.standing(state), "kept": kept}

    @router.get("/investigations/{key}")
    def read(key: str) -> dict[str, Any]:
        """One investigation with its report; reading it leaves no copy in the tool history."""
        try:
            state = lab.store.get(key)
        except ValueError as exc:
            raise _gone("investigation") from exc
        return {"id": key, "state": state, "standing": record.standing(state),
                "report": report.write(state)}  # fmt: skip

    @router.delete("/investigations/{key}")
    def delete(key: str, c: Ctx) -> dict[str, Any]:
        if not lab.store.delete(key):
            raise _gone("investigation")
        c.guardian.audit.append(OWNER, "lab.investigation.delete", "ok", {"id": key})
        return {"deleted": key}

    @router.get("/resources")
    def resources(c: Ctx) -> dict[str, Any]:
        """What this computer has, and what a calculation can expect of it now."""
        hw, now = detect(c.settings.data_dir), c.metrics.sample()
        waiting = c.jobs.jobs(statuses=["queued", "running"], limit=100)
        cores = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else hw.cpu_count
        limits = []
        if now.gpu_percent is None:
            limits.append("no graphics processor: everything runs on the processor")
        if (hw.mem_available_mb or 0) < 1500:
            limits.append("little free memory: fine meshes and several solvers at once may fail")
        if (hw.disk_free_mb or 0) < 1000:
            limits.append("little free disk space: large results cannot be kept")
        if (now.load_percent or 0) > 90:
            limits.append("the processor is busy: runs take longer than estimated")
        return {
            "at": time.time(), "cores": cores, "cpu": hw.cpu_model, "load_pct": now.load_percent,
            "cpu_pct": now.cpu_percent, "memory_mb": hw.mem_total_mb,
            "memory_free_mb": hw.mem_available_mb, "disk_free_mb": hw.disk_free_mb,
            "gpu": now.gpu_percent is not None, "limits": limits,
            "waiting": sum(j.status == "queued" for j in waiting),
            "running": sum(j.status == "running" for j in waiting),
            "rules": [
                "one experiment at a time, short ones first",
                "a study measures its first run and then takes as many runs as fit the time given",
                "solvers have time and memory limits and stop when they reach them",
            ],
        }  # fmt: skip

    return router
