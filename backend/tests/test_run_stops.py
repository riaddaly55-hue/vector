"""A run of several tools (``machine.studio``) ends with everything it started: when the chat is
stopped, when a step runs out of time and when a step breaks. Real tool service and Guardian,
stand-ins for the solvers. Found by the security audit of 2026-12-28."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

pytest.importorskip("numpy")

import tests.test_studio_run as run
import tests.test_tools as service
from vector.tools import studio
from vector.tools.forge import ForgeOut
from vector.tools.machine import _ONE

TOOLS = ("forge.design", "forge.fea", "forge.multibody", "forge.render")
BROKEN = {"job": "fj_0123456789abcdef", "error": {"code": "capacity_exhausted", "message": "full"}}


def _env(
    path: Path, monkeypatch: Any, slow: dict[str, float], broken: str = ""
) -> tuple[Any, list[str]]:
    e = service.make_env(path)
    fake: Any = SimpleNamespace(lab=None)
    run._answers(fake, monkeypatch)
    answer = fake.lab.tools.submit
    live: list[str] = []
    for tid in TOOLS:
        tool = e.registry.get(tid)

        async def handler(a: Any, ctx: Any, tid: str = tid) -> ForgeOut:
            d = a.model_dump()
            key = {"forge.design": d.get("action"), "forge.multibody": d.get("analysis")}.get(tid)
            key = key or tid
            live.append(key)
            try:
                await asyncio.sleep(slow.get(key, 0.01))
                if key == broken:
                    return ForgeOut(tool=tid, verdict="failed", data=BROKEN, text="failed")
                got = (await answer(tid, d)).result["output"]["data"]
                return ForgeOut(tool=tid, verdict="verified", data=got, text="")
            finally:
                live.remove(key)

        monkeypatch.setattr(tool, "handler", handler)
        monkeypatch.setattr(tool, "health", lambda _c: ("available", []))
    monkeypatch.setattr(e.registry.get("machine.studio"), "health", lambda _c: ("available", []))
    e.svc.base.lab = SimpleNamespace(tools=e.svc)
    e.svc.base.forge = SimpleNamespace(runner=SimpleNamespace(artifacts=run._Store()))
    return e, live


def _status(e: Any, tool: str) -> list[str]:
    return [r.status for r in e.svc.history(limit=30) if r.tool_id == tool]


@pytest.mark.anyio
async def test_stopping_the_chat_stops_the_run_and_its_steps(
    tmp_path: Path, monkeypatch: Any
) -> None:
    e, live = _env(tmp_path, monkeypatch, {k: 30 for k in (*TOOLS, "motion", "statics")})
    task = asyncio.create_task(e.svc.submit("machine.studio", {}, actor="user:owner"))
    for _ in range(200):
        await asyncio.sleep(0.02)
        if len(live) == 2:
            break
    assert len(live) == 2 and _ONE.locked()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.sleep(0.05)
    assert live == [] and not _ONE.locked() and not e.svc._tasks and not e.svc._inside
    assert _status(e, "machine.studio") == ["cancelled"]
    assert _status(e, "forge.fea") == ["cancelled"]


@pytest.mark.anyio
async def test_a_picture_out_of_time_stops_rendering(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(studio, "BUDGET", 1.0)
    e, live = _env(tmp_path, monkeypatch, {"forge.render": 30})
    rec = await e.svc.submit("machine.studio", {}, actor="user:owner")
    assert rec.status == "completed" and "Left out: Picture" in rec.result["output"]["text"]
    await asyncio.sleep(0.05)
    assert live == [] and _status(e, "forge.render") == ["cancelled"]


@pytest.mark.anyio
@pytest.mark.parametrize("step", ["statics", "simulate", "motion", "forge.fea"])
async def test_a_solver_that_fails_is_a_failed_check_with_its_reason(
    tmp_path: Path, monkeypatch: Any, step: str
) -> None:
    e, _ = _env(tmp_path, monkeypatch, {}, broken=step)
    rec = await e.svc.submit("machine.studio", {}, actor="user:owner")
    assert rec.status == "completed"
    out = rec.result["output"]
    assert out["verdict"] == "not_verified" and not out["data"]["ok"]
    assert any(c.get("why") == "full" for s in out["data"]["stages"] for c in s["calls"])


@pytest.mark.anyio
async def test_a_failed_build_gives_the_reason(tmp_path: Path, monkeypatch: Any) -> None:
    e, _ = _env(tmp_path, monkeypatch, {}, broken="build")
    rec = await e.svc.submit("machine.studio", {}, actor="user:owner")
    assert rec.status == "failed" and rec.error["code"] == "cad_failed"
    assert "full" in rec.error["message"] and not _ONE.locked()


@pytest.mark.anyio
async def test_a_step_that_breaks_takes_the_others_with_it(
    tmp_path: Path, monkeypatch: Any
) -> None:
    e, live = _env(tmp_path, monkeypatch, {"motion": 30, "forge.render": 30, "forge.fea": 30})
    monkeypatch.setattr(studio.plan, "controls", lambda *_a: 1 / 0)
    rec = await e.svc.submit("machine.studio", {}, actor="user:owner")
    assert rec.status == "failed"
    await asyncio.sleep(0.05)
    assert live == [] and not _ONE.locked()
