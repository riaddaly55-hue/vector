"""Parent side of the forge: run an operation in the worker and keep its declared outputs.

``ForgeRunner.run(operation, args, profile)`` starts ``python -I -m vector.forge.worker``
through the scientific ``WorkerExecutor`` (timeout, process group, capped output, capacity
limits). After a successful job, the files the operation declared are copied into the artifact
store ``<root>/<job id>/`` (size-capped) before the job directory is removed. The response
lists them as artifact references ``{"job": id, "name": file, "bytes": n, "sha256": ...}``.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import time
import uuid
from pathlib import Path
from typing import Any

from vector.forge.limits import ForgeLimits, Profile
from vector.scientific.errors import ComputeError
from vector.scientific.executor import WorkerExecutor

_JOB_RE = re.compile(r"^fj_[0-9a-f]{16}$")
_NAME_RE = re.compile(r"^[A-Za-z0-9_\-][A-Za-z0-9_.\-]{0,95}$")
MEDIA = {
    ".step": "model/step",
    ".stp": "model/step",
    ".stl": "model/stl",
    ".3mf": "model/3mf",
    ".json": "application/json",
    ".csv": "text/csv",
    ".gcode": "text/x-gcode",
    ".svg": "image/svg+xml",
    ".dxf": "image/vnd.dxf",
    ".net": "text/plain",
    ".cir": "text/plain",
    ".md": "text/markdown",
    ".png": "image/png",
    ".frd": "application/octet-stream",
    ".inp": "text/plain",
    ".xml": "application/xml",
    ".kicad_sch": "text/plain",
    ".kicad_pcb": "text/plain",
}


class ArtifactStore:
    def __init__(self, root: Path, *, max_total_mb: int = 4096) -> None:
        self.root = root
        self.max_total_mb = max_total_mb

    def path(self, job: str, name: str) -> Path | None:
        if not _JOB_RE.match(job) or not _NAME_RE.match(name) or ".." in name:
            return None
        p = self.root / job / name
        return p if p.is_file() else None

    def manifest(self, job: str) -> dict[str, Any] | None:
        if not _JOB_RE.match(job):
            return None
        m = self.root / job / "_manifest.json"
        return json.loads(m.read_text()) if m.is_file() else None

    def keep(
        self, job: str, workdir: str, names: list[str], cap_mb: int, meta: dict[str, Any]
    ) -> list[dict[str, Any]]:
        dest = self.root / job
        dest.mkdir(parents=True, exist_ok=True)
        kept: list[dict[str, Any]] = []
        budget = cap_mb * 1024 * 1024
        for name in names:
            if not _NAME_RE.match(name):
                continue
            src = os.path.join(workdir, name)
            if not os.path.isfile(src) or os.path.islink(src):
                continue
            size = os.path.getsize(src)
            if size > budget:
                kept.append({"job": job, "name": name, "skipped": "artifact size cap"})
                continue
            budget -= size
            shutil.copyfile(src, dest / name)
            digest = hashlib.sha256((dest / name).read_bytes()).hexdigest()
            kept.append(
                {
                    "job": job,
                    "name": name,
                    "bytes": size,
                    "sha256": digest,
                    "media_type": MEDIA.get(Path(name).suffix.lower(), "application/octet-stream"),
                }
            )
        (dest / "_manifest.json").write_text(json.dumps({**meta, "artifacts": kept}, indent=1))
        return kept

    def put_json(self, job: str, name: str, obj: Any) -> dict[str, Any] | None:
        """Keep a JSON document produced by the parent (e.g. the full result with meshes)."""
        if not _JOB_RE.match(job) or not _NAME_RE.match(name) or not name.endswith(".json"):
            return None
        dest = self.root / job
        dest.mkdir(parents=True, exist_ok=True)
        data = json.dumps(obj, separators=(",", ":")).encode("utf-8")
        (dest / name).write_bytes(data)
        return {
            "job": job,
            "name": name,
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
            "media_type": "application/json",
        }


class ForgeRunner:
    def __init__(self, artifacts: ArtifactStore, *, python: str | None = None) -> None:
        self.artifacts = artifacts
        self._pending: dict[str, list[dict[str, Any]]] = {}
        self.executor = WorkerExecutor(
            python,
            max_parallel=2,
            max_queue=4,
            queue_timeout_s=120.0,
            aggregate_memory_mb=8192,
            module="vector.forge.worker",
            collect=self._collect,
        )

    def _collect(self, workdir: str, response: dict[str, Any]) -> None:
        job = response.get("_job_echo") or ""
        meta = self._pending.get(job)
        if meta is None or not _JOB_RE.match(job):
            return
        names = [n for n in response.get("outputs", []) if isinstance(n, str)]
        meta.append(
            {"kept": self.artifacts.keep(job, workdir, names, meta[0]["cap_mb"], meta[0]["meta"])}
        )

    async def run(
        self, operation: str, args: dict[str, Any], profile: Profile = "standard"
    ) -> dict[str, Any]:
        limits = ForgeLimits.for_profile(profile)
        job = f"fj_{uuid.uuid4().hex[:16]}"
        meta = {
            "job": job,
            "operation": operation,
            "profile": profile,
            "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        self._pending[job] = [{"cap_mb": limits.max_artifact_mb, "meta": meta}]
        request = {
            "operation": operation,
            "args": args,
            "limits": limits.model_dump(),
            "job": job,
        }
        try:
            response = await self.executor.run(request, limits)
        except ComputeError as exc:
            return {"ok": False, "job": job, "error": exc.to_dict()}
        finally:
            pending = self._pending.pop(job, [])
        kept: list[dict[str, Any]] = next((p["kept"] for p in pending[1:] if "kept" in p), [])
        response["job"] = job
        response["artifacts"] = kept
        response.pop("_job_echo", None)
        return response
