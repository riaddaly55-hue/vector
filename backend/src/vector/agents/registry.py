"""Agent Registry: registration, discovery, capability matching, versions, configuration,
enable/disable and health. The Coordinator learns which agents exist only from here.

Definitions are versioned and immutable: registering an existing ``(id, version)`` with a
different definition is refused (bump the version instead). Every version is persisted, so
a run's assignments can always be traced to the exact definition used. Enable/disable and
configuration are user-only changes and survive restarts.
"""

from __future__ import annotations

import builtins
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from vector.agents.definitions import V0_PERMISSIONS, AgentDefinition
from vector.agents.executors import AgentExecutor
from vector.persistence.models import AgentDefinitionRow, AgentSettingRow
from vector.persistence.ports import Store
from vector.router.types import TaskCategory

CONFIG_KEYS = {"timeout_s": (float, 1.0, 3600.0)}
ModelProbe = Callable[[TaskCategory, str], str | None]  # -> None if available, else reason


class RegistryError(Exception):
    def __init__(self, code: str, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


@dataclass
class Entry:
    definition: AgentDefinition
    executor: AgentExecutor | None
    enabled: bool = True
    config: dict[str, Any] | None = None


class AgentRegistry:
    def __init__(
        self,
        store: Store,
        *,
        clock: Callable[[], datetime] | None = None,
        model_probe: ModelProbe | None = None,
    ) -> None:
        self.store = store
        self._clock = clock or (lambda: datetime.now(UTC))
        self._entries: dict[str, Entry] = {}
        self.model_probe = model_probe

    # ---- registration --------------------------------------------------------------------

    def register(self, d: AgentDefinition, executor: AgentExecutor | None = None) -> Entry:
        extra = set(d.permissions) - V0_PERMISSIONS
        if extra:
            raise RegistryError(
                "unsupported_permission",
                f"{d.id} requests {sorted(extra)}; only {sorted(V0_PERMISSIONS)} exist before "
                "the Tools Ecosystem",
            )
        now = self._clock()
        with self.store.transaction() as uow:
            stored = uow.agents.definition(d.id, d.version)
            if stored is not None and stored.digest != d.digest():
                raise RegistryError(
                    "version_conflict",
                    f"{d.id} {d.version} is already registered with a different definition; "
                    "bump the version",
                    409,
                )
            uow.agents.put_definition(
                AgentDefinitionRow(
                    agent_id=d.id,
                    version=d.version,
                    digest=d.digest(),
                    definition=d.model_dump(mode="json"),
                    created_at=now,
                )
            )
            setting = uow.agents.setting(d.id)
        entry = Entry(
            d,
            executor,
            enabled=setting.enabled if setting else True,
            config=dict(setting.config) if setting else {},
        )
        self._entries[d.id] = entry
        return entry

    def register_all(
        self, defs: Iterable[AgentDefinition], executor: AgentExecutor | None = None
    ) -> None:
        for d in defs:
            self.register(d, executor)

    def unregister(self, agent_id: str) -> None:
        self._entries.pop(agent_id, None)

    # ---- discovery -----------------------------------------------------------------------

    def get(self, agent_id: str) -> Entry | None:
        return self._entries.get(agent_id)

    def list(self, *, include_disabled: bool = True) -> list[Entry]:
        return [e for _, e in sorted(self._entries.items()) if include_disabled or e.enabled]

    def discover(
        self, category: str | None = None, *, kind: str | None = None
    ) -> builtins.list[Entry]:
        return [
            e
            for e in self.list(include_disabled=False)
            if (category is None or category in e.definition.task_categories)
            and (kind is None or e.definition.kind == kind)
        ]

    def match(self, categories: Iterable[str]) -> tuple[dict[str, Entry], builtins.list[str]]:
        """Pick one enabled agent per category (most specific first). Unmatched categories
        are returned, never silently dropped."""
        chosen: dict[str, Entry] = {}
        missing: builtins.list[str] = []
        for cat in categories:
            options = [e for e in self.discover(cat) if e.definition.kind == "specialist"]
            options.sort(key=lambda e: (len(e.definition.task_categories), e.definition.id))
            if options:
                chosen[cat] = options[0]
            else:
                missing.append(cat)
        return chosen, missing

    def versions(self, agent_id: str) -> builtins.list[AgentDefinitionRow]:
        with self.store.read() as uow:
            return list(uow.agents.definitions(agent_id))

    # ---- control (user only) -------------------------------------------------------------

    def _require(self, agent_id: str, actor: str) -> Entry:
        if not actor.startswith("user:"):
            raise RegistryError("forbidden", "only the user can change agent settings", 403)
        e = self._entries.get(agent_id)
        if e is None:
            raise RegistryError("not_found", f"agent {agent_id} is not registered", 404)
        return e

    def set_enabled(self, agent_id: str, enabled: bool, *, actor: str) -> Entry:
        e = self._require(agent_id, actor)
        if e.definition.kind == "coordinator" and not enabled:
            raise RegistryError("invalid", "the coordinator cannot be disabled")
        e.enabled = enabled
        self._save(e, actor)
        return e

    def configure(self, agent_id: str, config: dict[str, Any], *, actor: str) -> Entry:
        e = self._require(agent_id, actor)
        clean: dict[str, Any] = {}
        for k, v in config.items():
            if k not in CONFIG_KEYS:
                raise RegistryError("invalid", f"unknown setting {k!r}")
            typ, lo, hi = CONFIG_KEYS[k]
            try:
                val = typ(v)
            except (TypeError, ValueError) as exc:
                raise RegistryError("invalid", f"{k} must be a number") from exc
            if not lo <= val <= hi:
                raise RegistryError("invalid", f"{k} must be between {lo} and {hi}")
            clean[k] = val
        e.config = {**(e.config or {}), **clean}
        self._save(e, actor)
        return e

    def _save(self, e: Entry, actor: str) -> None:
        with self.store.transaction() as uow:
            uow.agents.put_setting(
                AgentSettingRow(
                    agent_id=e.definition.id,
                    enabled=e.enabled,
                    config=e.config or {},
                    updated_at=self._clock(),
                    updated_by=actor,
                )
            )

    def timeout_for(self, agent_id: str) -> float:
        e = self._entries[agent_id]
        return float((e.config or {}).get("timeout_s", e.definition.default_timeout_s))

    # ---- health --------------------------------------------------------------------------

    def health(self, agent_id: str, privacy: str = "personal") -> dict[str, Any]:
        e = self._entries.get(agent_id)
        if e is None:
            return {"agent_id": agent_id, "state": "unknown", "reasons": ["not registered"]}
        reasons: builtins.list[str] = []
        state = "available"
        if not e.enabled:
            state, reasons = "disabled", ["disabled by the user"]
        elif e.executor is None:
            state, reasons = "unavailable", ["no executor attached"]
        missing = [
            x
            for x in e.definition.depends_on
            if not x.startswith("vector.") and x not in self._entries
        ]
        if missing:
            state = "degraded" if state == "available" else state
            reasons.append(f"missing agent dependencies: {missing}")
        model = None
        if self.model_probe is not None and e.definition.kind == "specialist":
            model = self.model_probe(e.definition.model_task, privacy) or "available"
        return {
            "agent_id": agent_id,
            "version": e.definition.version,
            "state": state,
            "reasons": reasons,
            "executor": getattr(e.executor, "kind", None),
            "model_path": model,
            "implementation_status": e.definition.status,
        }

    def describe(self, e: Entry) -> dict[str, Any]:
        return {
            **e.definition.model_dump(mode="json"),
            "enabled": e.enabled,
            "config": e.config or {},
            "health": self.health(e.definition.id),
        }
