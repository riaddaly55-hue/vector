"""``vector doctor``: verifies that this machine can run V.E.C.T.O.R. safely."""

from __future__ import annotations

import importlib
import json
import sys
import tempfile
from dataclasses import asdict, dataclass
from enum import StrEnum

from vector.api.app import _default_dist
from vector.api.auth import load_or_create_token, token_file_is_private
from vector.guardian.audit import AuditLog
from vector.kernel.capabilities import CapabilityRegistry
from vector.kernel.config import Settings
from vector.kernel.errors import VectorError
from vector.kernel.hardware import detect
from vector.persistence import DB_FILENAME, Database, PersistenceError


class Status(StrEnum):
    PASS = "PASS"  # noqa: S105 - status label
    WARN = "WARN"
    FAIL = "FAIL"
    INFO = "INFO"


@dataclass
class Check:
    name: str
    status: Status
    detail: str


def run_checks(settings: Settings) -> list[Check]:
    checks: list[Check] = []

    def add(name: str, status: Status, detail: str) -> None:
        checks.append(Check(name, status, detail))

    py = sys.version_info
    add("python", Status.PASS if py >= (3, 12) else Status.FAIL, sys.version.split()[0])

    for mod in ("fastapi", "uvicorn", "wsproto", "pydantic", "pydantic_settings", "yaml"):
        try:
            importlib.import_module(mod)
            add(f"dependency:{mod}", Status.PASS, "importable")
        except ImportError as exc:
            add(f"dependency:{mod}", Status.FAIL, str(exc))

    try:
        settings.ensure_directories()
        with tempfile.NamedTemporaryFile(dir=settings.data_dir):
            pass
        add("data_dir", Status.PASS, str(settings.data_dir))
    except OSError as exc:
        add("data_dir", Status.FAIL, f"{settings.data_dir}: {exc}")
        return checks

    add(
        "network_binding",
        Status.PASS if not settings.allow_remote else Status.WARN,
        f"{settings.host}:{settings.port}" + (" (REMOTE ALLOWED)" if settings.allow_remote else ""),
    )

    load_or_create_token(settings.data_dir)
    add(
        "api_token",
        Status.PASS if token_file_is_private(settings.data_dir) else Status.FAIL,
        "private (0600)"
        if token_file_is_private(settings.data_dir)
        else "token file readable by others",
    )

    audit = AuditLog(settings.data_dir / "audit.db")
    try:
        result = audit.verify()
        add(
            "audit_chain",
            Status.PASS if result.ok else Status.FAIL,
            f"{result.records} records"
            + ("" if result.ok else f"; {result.detail} at seq {result.first_invalid_seq}"),
        )
    finally:
        audit.close()

    db_path = settings.data_dir / DB_FILENAME
    if not db_path.exists():
        add("database", Status.INFO, "not created yet (created on first `vector serve`)")
    else:
        try:
            db = Database.open(db_path, migrate=False)
            try:
                report = db.check(full=False)
            finally:
                db.close()
            add(
                "database",
                Status.PASS if report.ok else Status.FAIL,
                f"schema {report.to_dict()['schema_version']}, {report.integrity}"
                + (f"; {report.detail}" if report.detail else ""),
            )
        except PersistenceError as exc:
            add("database", Status.FAIL, str(exc))

    # Providers: configuration only. The doctor never contacts a provider.
    configured = [
        name
        for name, on in (
            ("anthropic", settings.anthropic_api_key is not None),
            ("openai_compat", bool(settings.openai_compat_base_url)),
            ("ollama", settings.ollama_enabled),
        )
        if on
    ]
    add(
        "ai_providers",
        Status.INFO,
        f"configured: {', '.join(configured)}"
        if configured
        else "none configured (V.E.C.T.O.R. runs without AI; see docs/providers.md)",
    )

    try:
        reg = CapabilityRegistry.load()
        add("capability_registry", Status.PASS, json.dumps(reg.summary()))
    except VectorError as exc:
        add("capability_registry", Status.FAIL, str(exc))

    hw = detect(settings.data_dir)
    add(
        "platform",
        Status.INFO,
        f"{hw.os} {hw.arch}, {hw.cpu_count} cpu, model={hw.cpu_model}, "
        f"avx2={hw.has_avx2}, crostini={hw.is_crostini}",
    )
    if hw.mem_available_mb is None:
        add("memory", Status.WARN, "could not read memory information")
    else:
        status = Status.PASS if hw.mem_available_mb >= 800 else Status.WARN
        add("memory", status, f"{hw.mem_available_mb} MB available / {hw.mem_total_mb} MB total")
    if hw.disk_free_mb is not None:
        add(
            "disk",
            Status.PASS if hw.disk_free_mb >= 1024 else Status.WARN,
            f"{hw.disk_free_mb} MB free",
        )
    add(
        "recommendations",
        Status.INFO,
        f"hud_tier={hw.recommended_hud_tier}, max_heavy_jobs={hw.recommended_max_heavy_jobs}, "
        f"local_llm_feasible={hw.local_llm_feasible}",
    )

    dist = settings.frontend_dist or _default_dist()
    if dist is not None and (dist / "index.html").is_file():
        add("hud_build", Status.PASS, str(dist))
    else:
        add("hud_build", Status.WARN, "frontend not built (run: pnpm --dir frontend build)")
    return checks


def run_doctor(settings: Settings, as_json: bool = False) -> int:
    checks = run_checks(settings)
    failed = any(c.status is Status.FAIL for c in checks)
    if as_json:
        print(json.dumps({"ok": not failed, "checks": [asdict(c) for c in checks]}, indent=2))
    else:
        for c in checks:
            print(f"[{c.status.value:4}] {c.name:24} {c.detail}")
        print("\nRESULT:", "FAIL" if failed else "OK")
    return 1 if failed else 0
