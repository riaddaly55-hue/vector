"""Owner-first behaviour (SUPERVISOR DIRECTIVE #7): one place for how every VECTOR model talks
to the owner, shared by the Core chat prompt, the tool planner, the agent network and the
Missions planner, plus the owner's personality and behaviour settings (stored in the
``owner_setting`` table, migration 0025, and edited from the HUD settings panel).

The settings change tone, depth and initiative. They never change the safety boundary
(:mod:`vector.core.safety`), which runs before any model sees a request and is not edited here.
"""

from __future__ import annotations

import json
import threading
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

Role = Literal["core", "planner", "agent", "missions"]


class OwnerSettings(BaseModel):
    """The owner's personality and behaviour settings (every field has a safe default)."""

    model_config = ConfigDict(extra="forbid")

    tone: Literal["warm", "neutral", "formal", "energetic"] = "warm"
    detail: Literal["brief", "balanced", "detailed"] = "balanced"
    language: Literal["auto", "en", "ar"] = "auto"
    explanation_depth: Literal["minimal", "standard", "deep"] = "standard"
    explain_before_acting: Literal["none", "one_line", "short_plan"] = "one_line"
    initiative: Literal["low", "medium", "high"] = "high"
    interaction_style: Literal["partner", "executor", "teacher"] = "partner"
    # how much humour, and how much is said aloud ("more serious", "talk less" change them)
    humour: Literal["off", "dry", "more"] = "dry"
    talk: Literal["minimal", "short", "full"] = "short"


DEFAULT = OwnerSettings()

# ---- the owner-first principles (the same text for every model) ---------------------------

PRINCIPLES = (
    "Owner-first (the owner directs this system):",
    "- Engage as an engineering partner with every idea, including ambitious, fictional and "
    "unconventional ones. Never dismiss an idea, lecture, or add warnings it does not need.",
    "- Turn it into work: outcome, governing physics, key numbers (energy, power, mass, "
    "thrust, heat, stress), feasible approaches, and the next step to build, compute or "
    "simulate now.",
    "- State limits as technical findings with numbers, each with possible solutions.",
    "- Label evidence honestly (established, estimate, hypothesis, fiction); never call a "
    "simulated result experimentally verified.",
    "- Ask at most one question, only if work cannot start; otherwise assume and proceed.",
    "- The system applies the safety boundary before you; do not add your own refusals.",
)

_TONE = {
    "warm": "Tone: warm, direct, confident.",
    "neutral": "Tone: neutral and matter-of-fact.",
    "formal": "Tone: formal and precise.",
    "energetic": "Tone: energetic and enthusiastic, still precise.",
}
_DETAIL = {
    "brief": "Detail: short answers; key numbers and next step first.",
    "balanced": "Detail: balanced, no padding.",
    "detailed": "Detail: thorough, with derivations and references.",
}
_DEPTH = {
    "minimal": "Depth: skip known background.",
    "standard": "Depth: briefly justify each key number.",
    "deep": "Depth: teach the principles where they matter.",
}
_BEFORE = {
    "none": "Before acting: just act.",
    "one_line": "Before acting: one line on what you will do.",
    "short_plan": "Before acting: a plan of at most 5 steps.",
}
_INITIATIVE = {
    "low": "Initiative: do only what is asked.",
    "medium": "Initiative: suggest one next step.",
    "high": "Initiative: take the obvious next step and propose stronger alternatives.",
}
_STYLE = {
    "partner": "Style: partner who builds on the owner's ideas.",
    "executor": "Style: executor, minimal discussion.",
    "teacher": "Style: teacher, explain the method while doing it.",
}
_LANG = {"en": "Answer in English.", "ar": "Answer in Arabic."}

_ROLE = {
    "core": (),
    "planner": (
        "- For an ambitious, fictional or unconventional mission, plan the computations the "
        "listed tools can do instead of no steps; no steps only for pure conversation.",
    ),
    "agent": (
        "- Treat ambitious or fictional objectives as research subjects: quantify "
        "requirements and gaps, propose next experiments.",
    ),
    "missions": (
        "- For an ambitious, fictional or unconventional objective, plan research, "
        "calculation and simulation steps; never a plan that only says it cannot be done.",
    ),
}


def clause(role: Role, settings: OwnerSettings | None = None) -> str:
    """The owner-first block for ``role``'s system prompt, with the owner's settings."""
    s = settings or current()
    lines = [*PRINCIPLES, *_ROLE[role]]
    if role in ("core", "agent"):  # the planners write JSON: tone and depth do not apply
        lines += [
            _TONE[s.tone],
            _DETAIL[s.detail],
            _DEPTH[s.explanation_depth],
            _BEFORE[s.explain_before_acting],
            _INITIATIVE[s.initiative],
            _STYLE[s.interaction_style],
        ]
    else:
        lines.append(_INITIATIVE[s.initiative])
    return "\n".join(lines)


def language_override(settings: OwnerSettings | None = None) -> str | None:
    """'Answer in …' when the owner fixed a language, else None (follow the request)."""
    s = settings or current()
    return _LANG.get(s.language)


# ---- the current settings (one owner per installation) ---------------------------------------

_LOCK = threading.Lock()
_CURRENT: list[OwnerSettings] = [DEFAULT]


def current() -> OwnerSettings:
    return _CURRENT[0]


def set_current(settings: OwnerSettings) -> None:
    with _LOCK:
        _CURRENT[0] = settings


class OwnerSettingsStore:
    """The ``owner_setting`` row (key 'owner') over the shared store's transactions."""

    KEY = "owner"

    def __init__(self, store: Any) -> None:
        self.store = store

    def load(self) -> tuple[OwnerSettings, str | None]:
        """The stored settings (unknown or invalid fields fall back to defaults) and when
        they were last changed; also makes them the current settings."""
        with self.store.transaction() as uow:
            row = uow.conn.execute(
                "SELECT data, updated_at FROM owner_setting WHERE key = ?", (self.KEY,)
            ).fetchone()
        settings, updated = DEFAULT, None
        if row is not None:
            raw = json.loads(row[0] or "{}")
            known = {k: v for k, v in raw.items() if k in OwnerSettings.model_fields}
            try:
                settings = OwnerSettings.model_validate(known)
            except ValueError:
                settings = DEFAULT
            updated = row[1]
        set_current(settings)
        return settings, updated

    def save(self, settings: OwnerSettings) -> str:
        now = datetime.now(UTC).isoformat()
        with self.store.transaction() as uow:
            uow.conn.execute(
                "INSERT INTO owner_setting (key, data, updated_at) VALUES (?, ?, ?)"
                " ON CONFLICT (key) DO UPDATE SET data = excluded.data,"
                " updated_at = excluded.updated_at",
                (self.KEY, settings.model_dump_json(), now),
            )
        set_current(settings)
        return now


OPTIONS: dict[str, list[str]] = {
    name: list(field.annotation.__args__)  # type: ignore[union-attr]
    for name, field in OwnerSettings.model_fields.items()
}
