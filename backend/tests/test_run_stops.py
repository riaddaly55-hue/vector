"""A run of several tools (``machine.studio``) ends with everything it started: when the chat is
stopped, when a step runs out of time and when a step breaks. Real tool service and Guardian,
stand-ins for the solvers. Found by the security audit of 2026-12-28."""

from __future__ import annotations

import asyncio
import contextlib
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

pytest.importorskip("numpy")

import tests.test_studio_run as run
import tests.test_tools as service
from vector.guardian.models import USER
from vector.tools import studio
from vector.tools.forge import ForgeOut
from vector.tools.machine import _ONE
from vector.tools.models import ToolError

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


def _effect(tmp_path: Path, side: str = "device_control") -> tuple[Any, list[str], asyncio.Event]:
    """One slot, a tool that holds it, and a tool whose effect must not happen once stopped."""
    done: list[str] = []
    go = asyncio.Event()

    async def hold(a: Any, ctx: Any) -> Any:
        await go.wait()
        return service.EchoOut(text="held")

    async def act(a: Any, ctx: Any) -> Any:
        done.append("sent")
        await asyncio.sleep(0.1)
        done.append("confirmed")
        return service.EchoOut(text=a.text)

    e = service.make_env(tmp_path, extra=[
        service.echo_tool("test.hold", handler=hold, timeout_s=30),
        service.echo_tool("test.act", handler=act, side_effect=side, timeout_s=30),
    ])  # fmt: skip
    e.svc._sem = asyncio.Semaphore(1)
    return e, done, go


async def _soon(e: Any, tool: str, status: str) -> Any:
    for _ in range(100):
        for r in e.svc.history(limit=10):
            if r.tool_id == tool and r.status == status:
                return r
        await asyncio.sleep(0.01)
    raise AssertionError(f"{tool} never became {status}")


@pytest.mark.anyio
@pytest.mark.parametrize("how", ["by id", "requester gone"])
async def test_a_call_stopped_in_the_queue_never_happens(tmp_path: Path, how: str) -> None:
    e, done, go = _effect(tmp_path)
    first = asyncio.create_task(e.svc.submit("test.hold", {"text": "x"}, actor="user:owner"))
    await _soon(e, "test.hold", "running")
    second = asyncio.create_task(e.svc.submit("test.act", {"text": "x"}, actor="user:owner"))
    waiting = await _soon(e, "test.act", "proposed")
    await asyncio.sleep(0.02)
    if how == "by id":
        e.svc.cancel(waiting.id, by="user:owner")
        assert (await second).status == "cancelled"  # at once, not when the place is free
    else:
        second.cancel()
        with pytest.raises(asyncio.CancelledError):
            await second
    go.set()
    assert (await first).status == "completed"
    await asyncio.sleep(0.02)
    assert done == [] and e.svc.get_record(waiting.id).status == "cancelled"
    third = await e.svc.submit("test.act", {"text": "y"}, actor="user:owner")  # the place is free
    assert third.status == "completed" and e.svc._sem._value == 1


@pytest.mark.anyio
async def test_a_change_that_has_begun_is_recorded_as_what_it_was(tmp_path: Path) -> None:
    e, done, _ = _effect(tmp_path)
    task = asyncio.create_task(e.svc.submit("test.act", {"text": "x"}, actor="user:owner"))
    rec = await _soon(e, "test.act", "running")
    await asyncio.sleep(0.02)
    task.cancel()  # the chat is gone: the switch that is being set gets its true record
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.sleep(0.2)
    assert done == ["sent", "confirmed"] and e.svc.get_record(rec.id).status == "completed"
    done.clear()
    task = asyncio.create_task(e.svc.submit("test.act", {"text": "z"}, actor="user:owner"))
    rec = await _soon(e, "test.act", "running")
    await asyncio.sleep(0.02)
    e.svc.cancel(rec.id, by="user:owner")  # stopped by the owner: it says what is not known
    got = await task
    assert got.status == "cancelled" and "may have happened" in got.error["message"]


@pytest.mark.anyio
async def test_a_second_click_does_not_make_a_queued_action_unstoppable(tmp_path: Path) -> None:
    e, done, go = _effect(tmp_path)
    ask = service.echo_tool("test.ask", handler=e.registry.get("test.act").handler, risk=4,
                            capabilities=("fs.delete",))  # fmt: skip
    ask.scopes = lambda a, ctx: [("fs.delete", str(ctx.workspace.root / "x"))]
    e.registry.register(ask)
    rec = await e.svc.submit("test.ask", {"text": "x"}, actor="user:owner")
    assert rec.status == "awaiting_approval"
    e.guardian.resolve(rec.approval_id, True, by=USER)
    hold = asyncio.create_task(e.svc.submit("test.hold", {"text": "x"}, actor="user:owner"))
    await _soon(e, "test.hold", "running")
    first = asyncio.create_task(e.svc.execute_approved(rec.id, by="user:owner"))
    await asyncio.sleep(0.03)
    with pytest.raises(ToolError) as err:
        await e.svc.execute_approved(rec.id, by="user:owner")
    assert err.value.status == 409
    e.svc.cancel(rec.id, by="user:owner")
    assert (await first).status == "cancelled"
    go.set()
    await hold
    assert done == []


@pytest.mark.anyio
async def test_a_child_nobody_waits_for_still_stops_with_its_parent(tmp_path: Path) -> None:
    e, done, _ = _effect(tmp_path)

    async def parent(a: Any, ctx: Any) -> Any:
        child = e.svc.submit("test.act", {"text": "x"}, actor=ctx.actor, within=ctx.execution_id)
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(child, 0.02)
        await asyncio.sleep(30)

    e.registry.register(service.echo_tool("test.parent", handler=parent, timeout_s=60))
    task = asyncio.create_task(e.svc.submit("test.parent", {"text": "x"}, actor="user:owner"))
    rec = await _soon(e, "test.parent", "running")
    await asyncio.sleep(0.05)
    e.svc.cancel(rec.id, by="user:owner")
    assert (await task).status == "cancelled"
    await asyncio.sleep(0.15)
    assert done == ["sent"] and not e.svc._stopped and not e.svc._inside
