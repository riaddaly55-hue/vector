"""ComputeEngine: validated request -> limited worker execution -> computation record.

The engine validates the specification against the operation's schema, refuses an operation
whose optional packages are not installed (without starting a worker), runs the worker with
the configured limits and builds a ``ComputationRecord`` for every outcome. It stores
nothing itself: the tool layer persists records.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import platform
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ValidationError

from vector.scientific.availability import missing, report
from vector.scientific.catalog import OPERATIONS
from vector.scientific.errors import ComputeError
from vector.scientific.executor import ENV, WorkerExecutor
from vector.scientific.limits import GOVERNANCE, STANDARD, ComputeLimits
from vector.scientific.ops import SEED
from vector.scientific.records import ComputationRecord, RecordStatus, Reproducibility
from vector.scientific.verify import Verification


def request_digest(operation: str, params: dict[str, Any], limits: ComputeLimits) -> str:
    body = json.dumps(
        [operation, params, limits.model_dump(mode="json", exclude=set(GOVERNANCE))],
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(body.encode()).hexdigest()


class ComputeEngine:
    def __init__(
        self,
        limits: ComputeLimits = STANDARD,
        executor: WorkerExecutor | None = None,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.limits = limits
        self.executor = executor or WorkerExecutor.for_limits(limits)
        self._clock = clock or (lambda: datetime.now(UTC))

    def missing_packages(self, operation: str) -> list[str]:
        op = OPERATIONS.get(operation)
        return [] if op is None else missing(*op.requires)

    def status(self) -> dict[str, Any]:
        return {
            "limits": self.limits.model_dump(mode="json"),
            "packages": report(),
            "operations": {
                name: {
                    "summary": op.summary,
                    "requires": list(op.requires),
                    "available": not missing(*op.requires),
                }
                for name, op in OPERATIONS.items()
            },
            "arbitrary_code_execution": "disabled",
            "workers": self.executor.stats(),
        }

    async def probe(self) -> dict[str, Any]:
        try:
            return await self.executor.probe(self.limits)
        except ComputeError as exc:
            return {"ok": False, "error": exc.to_dict()}

    async def compute(
        self,
        operation: str,
        params: dict[str, Any] | BaseModel,
        *,
        origin: dict[str, str] | None = None,
        cancel: asyncio.Event | None = None,
    ) -> ComputationRecord:
        op = OPERATIONS.get(operation)
        if op is None:
            raise ComputeError("unsupported_operation", f"unknown operation {operation!r}")
        raw = params.model_dump(mode="json") if isinstance(params, BaseModel) else dict(params)
        try:
            spec = op.spec.model_validate(raw)
        except ValidationError as exc:
            raise ComputeError(
                "invalid_request",
                "the request does not match the operation's schema",
                errors=[f"{'.'.join(str(x) for x in e['loc'])}: {e['msg']}" for e in exc.errors()][
                    :10
                ],
            ) from exc
        canonical = spec.model_dump(mode="json")
        base, repro = self._base(operation, raw, canonical, origin)
        absent = missing(*op.requires)
        if absent:
            err = ComputeError(
                "dependency_unavailable",
                f"{operation} needs the optional package(s) {', '.join(absent)}, which are not "
                "installed",
                missing=absent,
            )
            return self._failed(base, repro, err)
        request = {
            "operation": operation,
            "params": canonical,
            "limits": self.limits.model_dump(mode="json"),
        }
        try:
            resp = await self.executor.run(request, self.limits, cancel)
        except ComputeError as exc:
            return self._failed(base, repro, exc)
        libs = {k: str(v) for k, v in (resp.get("libraries") or {}).items()}
        repro = repro.model_copy(update={"python": libs.get("python", repro.python)})
        isolation = {k: str(v) for k, v in (resp.get("isolation") or {}).items()}
        if not resp.get("ok"):
            error = resp.get("error") or {"code": "worker_failed", "message": "no detail"}
            return ComputationRecord(
                **base,
                status="failed",
                verification=Verification(status="not_verified", summary="the computation failed"),
                errors=[error],
                duration_ms=int(resp.get("duration_ms") or 0),
                libraries=libs,
                isolation=isolation,
                reproducibility=repro,
            )
        verification = Verification.model_validate(resp["verification"])
        warnings = list(resp.get("warnings") or [])
        if resp.get("convergence") == "not_converged":
            warnings.append("the numerical method did not converge: the value is unreliable")
        return ComputationRecord(
            **base,
            status="completed",
            normalized=resp.get("normalized") or {},
            assumptions=list(resp.get("assumptions") or []),
            input_units=dict(resp.get("input_units") or {}),
            output=resp.get("output"),
            output_units=resp.get("output_units"),
            method=str(resp.get("method") or ""),
            precision=str(resp.get("precision") or ""),
            convergence=resp.get("convergence") or "unknown",
            verification=verification,
            warnings=warnings,
            limitations=list(resp.get("limitations") or []),
            duration_ms=int(resp.get("duration_ms") or 0),
            libraries=libs,
            isolation=isolation,
            reproducibility=repro,
        )

    def _base(
        self,
        operation: str,
        raw: dict[str, Any],
        canonical: dict[str, Any],
        origin: dict[str, str] | None,
    ) -> tuple[dict[str, Any], Reproducibility]:
        base = {
            "id": str(uuid.uuid4()),
            "operation": operation,
            "original_input": raw,
            "parameters": canonical,
            "limits": self.limits.model_dump(mode="json"),
            "origin": dict(origin or {}),
            "created_at": self._clock(),
        }
        repro = Reproducibility(
            request_digest=request_digest(operation, canonical, self.limits),
            python=platform.python_version(),
            platform=f"{platform.system()} {platform.machine()}",
            seed=SEED,
            environment={k: v for k, v in ENV.items() if k != "PATH"},
        )
        return base, repro

    def failed_record(
        self,
        operation: str,
        params: dict[str, Any],
        origin: dict[str, str] | None,
        exc: ComputeError,
    ) -> ComputationRecord:
        """A record for a computation that ended before the worker answered."""
        base, repro = self._base(operation, dict(params), dict(params), origin)
        return self._failed(base, repro, exc)

    def _failed(
        self, base: dict[str, Any], repro: Reproducibility, exc: ComputeError
    ) -> ComputationRecord:
        status: RecordStatus = (
            "timed_out"
            if exc.code == "timeout"
            else "cancelled"
            if exc.code == "cancelled"
            else "failed"
        )
        return ComputationRecord(
            **base,
            status=status,
            verification=Verification(status="not_verified", summary=f"no result: {exc.code}"),
            errors=[exc.to_dict()],
            duration_ms=int(exc.detail.get("wall_ms", 0) or 0),
            reproducibility=repro,
        )
