from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from vector.api.app import AppContext, build_context, create_app
from vector.guardian import AuditLog, Guardian
from vector.kernel.config import Settings, load_settings
from vector.kernel.events import EventBus


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for key in list(__import__("os").environ):
        if key.startswith("VECTOR_") or key == "GEMINI_API_KEY":
            monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("VECTOR_FORGE_WARM_WORKER", "false")  # no workers left waiting
    monkeypatch.chdir(tmp_path)  # no stray .env files


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return load_settings(
        profile="test", data_dir=str(tmp_path / "data"), frontend_dist=str(tmp_path / "nodist")
    )


@pytest.fixture
def workspace(settings: Settings) -> Path:
    settings.ensure_directories()
    return settings.resolved_workspace_roots[0]


@pytest.fixture
def bus() -> EventBus:
    return EventBus()


@pytest.fixture
def audit(tmp_path: Path) -> Iterator[AuditLog]:
    log = AuditLog(tmp_path / "audit" / "audit.db")
    yield log
    log.close()


@pytest.fixture
def guardian(audit: AuditLog, bus: EventBus, workspace: Path) -> Guardian:
    return Guardian(audit, bus, [workspace], approval_ttl_seconds=60)


@pytest.fixture
def ctx(settings: Settings) -> Iterator[AppContext]:
    context = build_context(settings)
    yield context
    context.close()


@pytest.fixture
def client(settings: Settings, ctx: AppContext) -> Iterator[TestClient]:
    app = create_app(settings, ctx)
    with TestClient(app, base_url="http://127.0.0.1:8765") as c:
        yield c


@pytest.fixture
def auth(ctx: AppContext) -> dict[str, str]:
    return {"Authorization": f"Bearer {ctx.token}"}
