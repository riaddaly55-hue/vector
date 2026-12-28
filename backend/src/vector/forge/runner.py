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
import stat
import time
import uuid
from pathlib import Path
from typing import Any

from vector.forge.designs import WARM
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
    ".nc": "text/x-gcode",
    ".svg": "image/svg+xml",
    ".dxf": "image/vnd.dxf",
    ".net": "text/plain",
    ".c": "text/plain",
    ".hex": "text/plain",
    ".zip": "application/zip",
    ".cir": "text/plain",
    ".md": "text/markdown",
    ".png": "image/png",
    ".frd": "application/octet-stream",
    ".inp": "text/plain",
    ".xml": "application/xml",
    ".kicad_sch": "text/plain",
    ".kicad_pcb": "text/plain",
    ".glb": "model/gltf-binary",
    ".mp4": "video/mp4",
}


def _copy_hashed(src: str, dst: Path) -> str:
    """Copy in chunks without following links; return the SHA-256 of the bytes copied."""
    h = hashlib.sha256()
    fd = os.open(src, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    with os.fdopen(fd, "rb") as fin, open(dst, "wb") as fout:
        while chunk := fin.read(1 << 20):
            h.update(chunk)
            fout.write(chunk)
    return h.hexdigest()


class ArtifactStore:
    def __init__(self, root: Path, *, max_total_mb: int = 4096) -> None:
        self.root = root
        self.max_total_mb = max_total_mb

    def path(self, job: str, name: str) -> Path | None:
        if not _JOB_RE.fullmatch(job) or not _NAME_RE.fullmatch(name) or ".." in name:
            return None
        p = self.root / job / name
        return p if p.is_file() else None

    def manifest(self, job: str) -> dict[str, Any] | None:
        if not _JOB_RE.fullmatch(job):
            return None
        m = self.root / job / "_manifest.json"
        return json.loads(m.read_text()) if m.is_file() else None

    def usage_bytes(self) -> int:
        total = 0
        if self.root.is_dir():
            for d in self.root.iterdir():
                if d.is_dir() and _JOB_RE.fullmatch(d.name):
                    total += sum(f.stat().st_size for f in d.iterdir() if f.is_file())
        return total

    def make_room(self, incoming: int, keep_job: str) -> int:
        """Delete the oldest jobs until ``incoming`` more bytes fit under ``max_total_mb``.

        Returns the number of jobs removed. The job being written is never removed.
        """
        limit = self.max_total_mb * 1024 * 1024
        used = self.usage_bytes()
        if used + incoming <= limit or not self.root.is_dir():
            return 0
        jobs = sorted(
            (d for d in self.root.iterdir() if d.is_dir() and _JOB_RE.fullmatch(d.name)),
            key=lambda d: d.stat().st_mtime,
        )
        removed = 0
        for d in jobs:
            if used + incoming <= limit:
                break
            if d.name == keep_job:
                continue
            size = sum(f.stat().st_size for f in d.iterdir() if f.is_file())
            shutil.rmtree(d, ignore_errors=True)
            used -= size
            removed += 1
        return removed

    def keep(
        self, job: str, workdir: str, names: list[str], cap_mb: int, meta: dict[str, Any]
    ) -> list[dict[str, Any]]:
        dest = self.root / job
        dest.mkdir(parents=True, exist_ok=True)
        incoming = 0
        for name in names:
            src = os.path.join(workdir, name)
            if _NAME_RE.fullmatch(name) and os.path.isfile(src):
                incoming += os.path.getsize(src)
        self.make_room(min(incoming, cap_mb * 1024 * 1024), job)
        kept: list[dict[str, Any]] = []
        budget = cap_mb * 1024 * 1024
        for name in names:
            if not _NAME_RE.fullmatch(name):
                continue
            src = os.path.join(workdir, name)
            try:
                st = os.lstat(src)
            except OSError:
                continue
            # regular files only, never a link (symbolic or hard) to something else
            if not stat.S_ISREG(st.st_mode) or st.st_nlink > 1:
                continue
            size = st.st_size
            if size > budget:
                kept.append({"job": job, "name": name, "skipped": "artifact size cap"})
                continue
            budget -= size
            digest = _copy_hashed(src, dest / name)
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
        if not _JOB_RE.fullmatch(job) or not _NAME_RE.fullmatch(name) or not name.endswith(".json"):
            return None
        return self._put(job, name, json.dumps(obj, separators=(",", ":")).encode("utf-8"))

    def put_text(self, job: str, name: str, text: str) -> dict[str, Any] | None:
        """Keep a report (Markdown) or table (CSV) written by the parent."""
        if (
            not _JOB_RE.fullmatch(job)
            or not _NAME_RE.fullmatch(name)
            or not name.endswith((".md", ".csv"))
        ):
            return None
        return self._put(job, name, text.encode("utf-8"))

    def _put(self, job: str, name: str, data: bytes) -> dict[str, Any]:
        dest = self.root / job
        dest.mkdir(parents=True, exist_ok=True)
        self.make_room(len(data), job)
        (dest / name).write_bytes(data)
        return {
            "job": job,
            "name": name,
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
            "media_type": MEDIA[Path(name).suffix],
        }


# operation families whose worker may start a solver binary (see ``worker.SOLVERS``); "opt"
# runs CalculiX for FEA sizing
SOLVER_OPERATIONS = frozenset({"fea", "opt", "design", "circuit", "firmware"})
SOLVER_SINGLE = frozenset({"cad.slice"})


def new_job_id() -> str:
    return f"fj_{uuid.uuid4().hex[:16]}"


class ForgeRunner:
    def __init__(
        self, artifacts: ArtifactStore, *, python: str | None = None, warm: bool = False
    ) -> None:
        """``warm``: keep one spare worker started ahead of the next job (see WorkerExecutor);
        the application turns it on with the ``forge_warm_worker`` setting."""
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
            warm_args=("--warm", WARM[0]) if warm else None,
        )

    def _collect(self, workdir: str, response: dict[str, Any]) -> None:
        job = response.get("_job_echo") or ""
        meta = self._pending.get(job)
        if meta is None or not _JOB_RE.fullmatch(job):
            return
        names = [n for n in response.get("outputs", []) if isinstance(n, str)]
        meta.append(
            {"kept": self.artifacts.keep(job, workdir, names, meta[0]["cap_mb"], meta[0]["meta"])}
        )

    async def run(
        self,
        operation: str,
        args: dict[str, Any],
        profile: Profile = "standard",
        job: str | None = None,
    ) -> dict[str, Any]:
        limits = ForgeLimits.for_profile(profile)
        if self.executor.warm_args and args.get("design") in WARM:
            self.executor.warm_args = ("--warm", args["design"])  # the next spares prepare it
        if operation.split(".", 1)[0] in SOLVER_OPERATIONS or operation in SOLVER_SINGLE:
            limits = limits.model_copy(update={"reserve_memory_mb": 2 * limits.memory_mb})
        job = job if job and _JOB_RE.fullmatch(job) else new_job_id()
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
