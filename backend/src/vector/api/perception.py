"""Camera perception REST routes (Day 5, ADR-0026; token required; the token holder is the owner).

* ``POST /events`` — the browser reports consent and camera state changes; each one is written
  to the Guardian audit log (``perception.<event>``). Starting the camera without recorded consent
  is refused.
* ``POST /observations`` — a structured observation (no pixels: the schema has no field for them).
  Refused without consent or when perception is disabled. Kept in memory only.
* ``GET /latest`` — the latest observation as a scene plus an EN/AR explanation.
* ``POST /requests/{id}/decline`` — the user declined a Core request to look.
* ``POST /remember`` — the user explicitly stores a text summary of the latest observation as a
  memory (user-confirmed; no image). ``DELETE /observations`` forgets observations.
* ``GET /models`` and ``GET /models/{name}`` — the allowlisted model files, served only when the
  file on disk matches its pinned SHA-256.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from vector.api.data import Ctx
from vector.core.perception import Outcome, Seen
from vector.perception import explain as EX
from vector.perception.models import BY_NAME, MODELS
from vector.perception.observation import Observation
from vector.tools.perception import EventType, Pending, PerceptionError, PerceptionService

ACTOR = "user:owner"
_HASHED: dict[tuple[str, float, int], bool] = {}


class EventBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: EventType
    # small, typed details only (resolution, fps, reason, mode, action); never device names
    detail: dict[str, str | int | float | bool | None] = Field(default_factory=dict, max_length=12)


class ObservationBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    conversation_id: str | None = Field(default=None, max_length=64)
    observation: Observation


class DeclineBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(default="declined", max_length=120)


class RememberBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    conversation_id: str | None = Field(default=None, max_length=64)
    note: str | None = Field(default=None, max_length=300)
    language: str = Field(default="en", pattern="^(en|ar)$")


_NUMBERS = {"width", "height", "fps", "blocks", "ms", "frames"}
_WORDS = {"facing", "reason", "mode", "action", "gesture", "language", "source"}
_WORD = re.compile(r"[\w.: -]{1,80}")
# what hands and text reading may write into the audit log: lines a minute for each kind.
# Consent and the camera's own events are always written.
_CHATTY = {"gesture_mode_changed", "gesture_action", "ocr_run"}
_PER_MINUTE = 40


def _clean(detail: dict[str, Any]) -> dict[str, Any]:
    """Only the known keys, each with the kind of value it is for."""
    out: dict[str, Any] = {}
    for k, v in detail.items():
        if k in _NUMBERS and isinstance(v, int | float) and not isinstance(v, bool):
            if 0 <= v <= 1e6:
                out[k] = v
        elif k in _WORDS and isinstance(v, str) and _WORD.fullmatch(v):
            out[k] = v
    return out


class _Pace:
    """Counts the lines of each chatty event and holds back those beyond the limit."""

    def __init__(self) -> None:
        self._seen: dict[str, tuple[float, int]] = {}

    def held(self, kind: str, now: float) -> int | None:
        """None: write nothing. Otherwise how many were held back since the last line."""
        since, n = self._seen.get(kind, (now, 0))
        left = 0
        if now - since >= 60:
            left, since, n = max(0, n - _PER_MINUTE), now, 0
        self._seen[kind] = (since, n + 1)
        return left if n < _PER_MINUTE else None


class ServicePerceptionPort:
    """The Core's perception port over the in-memory service."""

    def __init__(self, svc: PerceptionService, *, wait_s: float) -> None:
        self.svc = svc
        self.wait_s = wait_s

    @property
    def enabled(self) -> bool:
        return self.svc.enabled

    def latest(self, conversation_id: str) -> Seen | None:
        st = self.svc.latest(conversation_id)
        return None if st is None else Seen(st.observation, st.age(self.svc.now()))

    def open(self, kind: str, language: str, conversation_id: str) -> Pending:
        return self.svc.open_request(kind, language, conversation_id)

    def request_id(self, pending: Any) -> str:
        return str(pending.id)

    async def wait(self, pending: Any) -> Outcome:
        st = await self.svc.wait(pending, self.wait_s)
        if st is None:
            return Outcome(None, pending.reason or "timeout")
        return Outcome(Seen(st.observation, st.age(self.svc.now())), "")


def models_dir(c: Any) -> Path:
    d: Path | None = c.settings.perception_models_dir
    return d or (c.settings.data_dir / "models" / "perception")


def _verified(path: Path, sha: str) -> bool:
    try:
        st = path.stat()
    except OSError:
        return False
    key = (str(path), st.st_mtime, st.st_size)
    if key not in _HASHED:
        h = hashlib.sha256()
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        _HASHED[key] = h.hexdigest() == sha
    return _HASHED[key]


def build_router(api_prefix: str, deps: list[Any]) -> APIRouter:
    router = APIRouter(prefix=f"{api_prefix}/perception", dependencies=deps)
    pace = _Pace()

    def svc(c: Any) -> PerceptionService:
        s: PerceptionService | None = c.tools.base.perception
        if s is None:
            raise HTTPException(
                503, {"code": "unavailable", "message": "perception not configured"}
            )
        return s

    def fail(exc: PerceptionError) -> HTTPException:
        return HTTPException(exc.status, {"code": exc.code, "message": exc.message})

    @router.get("/status")
    def status(c: Ctx) -> dict[str, Any]:
        out = svc(c).status()
        d = models_dir(c)
        out["models"] = [
            {
                "name": m.name,
                "task": m.task,
                "licence": m.licence,
                "default": m.default,
                "available": (d / m.name).is_file(),
            }
            for m in MODELS
        ]
        out["face_recognition"] = False
        return out

    @router.post("/events")
    def event(body: EventBody, c: Ctx) -> dict[str, Any]:
        detail = _clean(body.detail)
        try:
            st = svc(c).record_event(body.type, detail)
        except PerceptionError as exc:
            c.guardian.audit.append(
                ACTOR, f"perception.{body.type}", "refused", {"code": exc.code, **detail}
            )
            raise fail(exc) from exc
        if body.type in _CHATTY:
            held = pace.held(body.type, svc(c).now())
            if held is None:
                return st
            if held:
                detail["held_back"] = held
        c.guardian.audit.append(ACTOR, f"perception.{body.type}", "recorded", detail)
        return st

    @router.post("/observations")
    def observe(body: ObservationBody, c: Ctx) -> dict[str, Any]:
        s = svc(c)
        try:
            st = s.accept(body.observation, conversation_id=body.conversation_id)
        except PerceptionError as exc:
            c.guardian.audit.append(ACTOR, "perception.observation", "refused", {"code": exc.code})
            raise fail(exc) from exc
        c.guardian.audit.append(
            ACTOR,
            "perception.observation",
            "accepted",
            {**body.observation.summary(), "request_id": body.observation.request_id},
        )
        return {
            "conversation_id": st.conversation_id,
            "scene": EX.scene(st.observation),
            "explanation": EX.explain(st.observation, "en"),
        }

    @router.get("/latest")
    def latest(
        c: Ctx,
        conversation_id: str | None = Query(default=None, max_length=64),
        lang: str = Query(default="en", pattern="^(en|ar)$"),
    ) -> dict[str, Any]:
        s = svc(c)
        st = s.latest(conversation_id)
        if st is None:
            raise HTTPException(404, {"code": "not_found", "message": "no recent observation"})
        return {
            "age_s": round(st.age(s.now()), 1),
            "scene": EX.scene(st.observation),
            "explanation": EX.explain(st.observation, "ar" if lang == "ar" else "en"),
        }

    @router.delete("/observations")
    def forget(
        c: Ctx, conversation_id: str | None = Query(default=None, max_length=64)
    ) -> dict[str, Any]:
        n = svc(c).forget(conversation_id)
        c.guardian.audit.append(ACTOR, "perception.forget", "ok", {"removed": n})
        return {"removed": n}

    @router.post("/requests/{request_id}/decline")
    def decline(request_id: str, body: DeclineBody, c: Ctx) -> dict[str, Any]:
        ok = svc(c).decline(request_id, body.reason)
        c.guardian.audit.append(
            ACTOR,
            "perception.request_declined",
            "ok" if ok else "unknown",
            {"request_id": request_id[:40]},
        )
        if not ok:
            raise HTTPException(404, {"code": "not_found", "message": "no such pending request"})
        return {"declined": True}

    @router.post("/remember")
    def remember(body: RememberBody, c: Ctx) -> dict[str, Any]:
        s = svc(c)
        st = s.latest(body.conversation_id)
        if st is None:
            raise HTTPException(404, {"code": "not_found", "message": "no recent observation"})
        ex = EX.explain(st.observation, "ar" if body.language == "ar" else "en")
        when = st.observation.frame.captured_at.date().isoformat()
        prefix = "ملاحظة الكاميرا" if body.language == "ar" else "Camera observation"
        content = f"{prefix} ({when}): {ex['summary']}"
        if body.note:
            content += f" — {body.note}"
        report = c.core.memory.remember(
            content[:500], actor=ACTOR, kind="event", importance=2, subject="camera observation"
        )
        c.guardian.audit.append(
            ACTOR,
            "perception.remember",
            "ok",
            {"memories": len(report.created) + len(report.reinforced)},
        )
        return {"stored": content[:500], "report": report.as_dict(), "image_stored": False}

    @router.get("/models")
    def models(c: Ctx) -> dict[str, Any]:
        d = models_dir(c)
        return {
            "items": [
                {
                    "name": m.name,
                    "task": m.task,
                    "size": m.size,
                    "sha256": m.sha256,
                    "licence": m.licence,
                    "description": m.description,
                    "default": m.default,
                    "available": (d / m.name).is_file(),
                }
                for m in MODELS
            ],
            "fetch": "scripts/perception/fetch_perception_models.py",
        }

    @router.get("/models/{name}")
    def model_file(name: str, c: Ctx) -> FileResponse:
        m = BY_NAME.get(name)
        if m is None:
            raise HTTPException(404, {"code": "not_found", "message": "unknown model"})
        path = models_dir(c) / m.name
        if not _verified(path, m.sha256):
            raise HTTPException(
                404,
                {
                    "code": "model_missing",
                    "message": f"{m.name} is missing or does not match its pinned hash; run "
                    "scripts/perception/fetch_perception_models.py",
                },
            )
        return FileResponse(
            path,
            media_type="application/octet-stream",
            headers={"cache-control": "private, max-age=86400"},
        )

    return router
