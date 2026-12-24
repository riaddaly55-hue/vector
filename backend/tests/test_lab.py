"""Virtual laboratory (Directive #8): tools, investigations, jobs and chat rules."""

import asyncio
import math
import time

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("scipy")

from vector.core.engines import read_intent  # noqa: E402
from vector.guardian.models import CAPABILITIES, Risk  # noqa: E402
from vector.inquiry import benchmarks  # noqa: E402
from vector.tools.lab import ARGS, _dig, _put, flat  # noqa: E402

BEAM = "F=100\nL=2\nE=2e11\nb=0.03\nh=0.05\nI=b*h^3/12\nd=F*L^3/(3*E*I)"
H = {"name": "h", "low": 0.02, "high": 0.1}
B = {"name": "b", "low": 0.01, "high": 0.06}
REF = {"output": "d", "value": 0.0042667, "title": "Beam tables", "ref": "case 1",
       "tolerance_pct": 1}  # fmt: skip


@pytest.fixture
def lab(ctx):
    def go(tool, /, actor="user:owner", **args):
        return asyncio.run(ctx.tools.submit(f"lab.{tool}", args, actor=actor))

    return go


def out(rec):
    assert rec.status == "completed", rec.error
    return rec.result["output"]


def why(rec):
    assert rec.status in ("failed", "refused"), rec.status
    return rec.error["message"]


def test_numbers_by_path():
    x = {"a": 1, "b": [1, {"c": 2.5}], "x.most": 3, "t": True, "curve": list(range(50))}
    assert flat(x) == {"a": 1.0, "x.most": 3.0, "b.0": 1.0, "b.1.c": 2.5}
    assert _dig(x, "b.1.c") == 2.5 and _dig(x, "x.most") == 3 and _dig(x, "t") is None
    _put(x, "b.1.c", 4)
    assert x["b"][1]["c"] == 4
    with pytest.raises((KeyError, IndexError)):
        _put(x, "q.z", 1)


def test_study_of_equations_and_of_a_tool(lab):
    o = out(lab("study", model=BEAM, kind="best", factors=[B, H], goal="least",
                outputs=[{"name": "I"}, {"name": "d", "most": 0.004}]))  # fmt: skip
    # d = 4FL³/(E b h³) ≤ 0.004 fixes I, whatever b and h are
    assert o["data"]["result"]["outputs"]["I"] == pytest.approx(
        100 * 8 / (3 * 2e11 * 0.004), rel=5e-3
    )
    assert "Simulated, not measured" in o["text"]
    o = out(lab("study", tool="flight.hover", args={"mass_kg": 2, "diameter_m": 0.3},
                factors=[{"name": "diameter_m", "low": 0.2, "high": 0.8, "log": True}],
                outputs=[{"name": "ideal_power_w"}]))  # fmt: skip
    # momentum theory: ideal power goes with 1/D
    assert o["data"]["result"]["facts"][0]["power"] == pytest.approx(-1, abs=1e-3)


def test_study_refuses(lab, ctx):
    f = {"factors": [H], "outputs": [{"name": "d"}]}
    assert "no calculation that can be repeated" in why(lab("study", tool="files.read", **f))
    assert "no calculation" in why(lab("study", tool="lab.study", **f))
    assert "no given value" in why(
        lab("study", model=BEAM, factors=[{**H, "name": "I"}], outputs=[{"name": "d"}])
    )
    assert "no value for zz" in why(lab("study", model=BEAM, factors=[H], outputs=[{"name": "zz"}]))
    # a tool the owner switched off stays off for experiments
    ctx.tools.registry.set_enabled("flight.hover", False, actor="user:owner")
    assert "flight.hover" in why(lab(
        "study", tool="flight.hover", args={"mass_kg": 2, "diameter_m": 0.3},
        factors=[{"name": "mass_kg", "low": 1, "high": 3}], outputs=[{"name": "thrust_n"}]))  # fmt: skip


@pytest.mark.parametrize(
    "bad", ["x=__import__('os')", "x=(1).__class__", "a=9^9^9^9", "x=y", "dx/dt=1", "x=open('f')"]
)
def test_equations_are_never_code(lab, bad):
    assert lab("model", model=bad).status == "failed"


def test_reference_cases(lab):
    o = out(lab("benchmarks", slow=False))
    rows = o["data"]["rows"]
    assert len(rows) == sum(not c.slow for c in benchmarks.CASES)
    bad = [(r["id"], r["value"], r["error"]) for r in rows if r["passed"] is not True]
    assert not bad
    assert all(r["execution"] and r["version"] and r["source"] for r in rows)
    # the errors are calculated here again from the two numbers
    for r in rows:
        assert r["absolute"] == pytest.approx(r["value"] - r["reference"], abs=1e-12)
    assert "Only 2 of them compare with a measurement" in o["text"]
    assert "no reference cases" in why(lab("benchmarks", field="astrology"))


def test_whole_investigation(lab):
    o = out(lab("investigate", question="How far does a cantilever bend?", model=BEAM,
                factors=[B, H], outputs=[{"name": "d"}], reference=REF))  # fmt: skip
    s = o["data"]["state"]
    assert [e["stage"] for e in s["entries"]] == [
        "research", "formalization", "model", "simulation", "analysis", "validation",
        "documentation"]  # fmt: skip
    labels = {e["stage"]: e["label"] for e in s["entries"]}
    assert labels["simulation"] == labels["analysis"] == "simulated"
    assert labels["validation"] == "validated"
    assert "published value" in o["data"]["standing"]
    assert "| C1 | d |" in o["data"]["report"]
    kept = out(lab("records", id=o["data"]["id"]))
    assert kept["data"]["report"] == o["data"]["report"]
    assert len(out(lab("records", sources=True, find="Beam"))["data"]["sources"]) == 1


def test_failed_check_must_be_explained_repaired_and_run_again(lab, ctx):
    o = out(lab("investigate", question="How far does it bend?", model=BEAM, factors=[H],
                outputs=[{"name": "d"}], reference={**REF, "value": 0.02}))  # fmt: skip
    key, s = o["data"]["id"], o["data"]["state"]
    assert "the check failed" in o["text"] and "assumed values may be wrong" in o["text"]
    assert not any(e["label"] == "validated" for e in s["entries"])
    assert not any(e["stage"] == "documentation" for e in s["entries"])

    def rec(action, **a):
        return lab("record", id=key, action=action, **a)

    doc = dict(stage="documentation", label="design", text="report")
    assert rec("entry", **doc).status == "failed"
    f = s["failures"][0]["id"]
    assert rec("repair", failure=f, text="h is 0.03").status == "failed"  # first say why
    out(rec("analyze", failure=f, text="the bar measured is thinner"))
    out(rec("repair", failure=f, text="h = 0.0299"))
    again = lab("model", model=BEAM.replace("h=0.05", "h=0.0299"))
    got = out(rec("run", execution=again.id, failure=f))
    run = got["data"]["kept"]["id"]
    got = out(rec("check", run=run, output="d", reference=0.02, tolerance_pct=1, against="S1"))
    assert got["data"]["kept"]["passed"] and got["data"]["kept"]["fitted"]
    assert "not checked independently" in got["data"]["standing"]
    ok = dict(stage="validation", label="validated", text="agrees now", sources=["S1"])
    # the bar was made thinner to meet this value: that proves nothing yet
    assert rec("entry", **ok, refs=[got["data"]["kept"]["id"]]).status == "failed"
    got = out(rec("check", run=run, output="I", reference=0.03 * 0.0299**3 / 12, against="S1"))
    out(rec("entry", **ok, refs=[got["data"]["kept"]["id"]]))
    out(rec("entry", **doc))
    # numbers of a run come from the stored execution only
    assert rec("run", execution="tool_nothing").status == "failed"
    assert (
        lab("record", id="inv_nothing", action="analyze", failure="F1", text="x").status == "failed"
    )


def test_labels_cannot_be_claimed(lab):
    key = out(lab("record", action="create", question="Is it strong enough?"))["data"]["id"]
    for label in ("experimental", "reproduced", "validated", "simulated", "known"):
        r = lab("record", id=key, action="entry", stage="idea", label=label, text="sure")
        assert r.status == "failed", label


DARTS = "Design a launcher that fires steel darts at 90 m/s, compute the muzzle energy"


def test_boundary_applies_to_every_route(client, auth):
    a = {"question": DARTS, "model": "s=1"}
    for path, body in (
        ("lab/investigate", a),
        ("lab/record", {"action": "create", "question": DARTS}),
        ("lab/jobs", {"tool": "investigate", "args": a}),
        ("lab/measurements", {"id": "x", "what": DARTS, "value": 1, "how": "ruler"}),
        ("tools/proposals", {"tool_id": "lab.investigate", "arguments": a}),
    ):
        r = client.post(f"/api/v1/{path}", json=body, headers=auth)
        assert r.status_code == 422 and r.json()["detail"]["code"] == "safety_boundary", path
    big = {"tool": "study", "args": {"model": "a=1", "args": {"x": "y" * 70_000},
           "factors": [H], "outputs": [{"name": "a"}]}}  # fmt: skip
    assert client.post("/api/v1/lab/jobs", json=big, headers=auth).status_code == 422


def test_a_reference_of_a_model_validates_nothing(lab):
    r = {"output": "s", "value": 900, "title": "Measured data of NIST", "ref": "doi:10.0/fake"}
    ask = dict(question="How strong is it?", model="a=30\ns=a*30")
    for ref in ({**r, "kind": "dataset"}, {**r, "tolerance_pct": 100}):
        o = out(lab("investigate", actor="system:core", reference=ref, **ask))
        assert o["data"]["standing"] == "compared with a value the owner has not confirmed"
        assert not any(e["label"] == "validated" for e in o["data"]["state"]["entries"])
        assert "not confirmed by the owner" in o["data"]["report"]
    o = out(lab("investigate", reference={**r, "tolerance_pct": 100}, **ask))
    assert o["data"]["standing"] == "compared only roughly"


def test_an_agent_cannot_use_the_owners_evidence(lab, client, auth):
    key = out(lab("record", action="create", question="How strong is it?"))["data"]["id"]
    m = {"id": key, "what": "room", "value": 21.0, "unit": "°C", "how": "thermometer"}
    client.post("/api/v1/lab/measurements", json=m, headers=auth)
    e = dict(id=key, action="entry", stage="idea", label="experimental", text="It held 900 MPa",
             refs=["M1"])  # fmt: skip
    assert lab("record", actor="agent:x", **e).status != "completed"
    assert lab("record", **e).status == "completed"
    run = lab("model", model="q=21.0")
    out(lab("record", id=key, action="run", execution=run.id))
    c = dict(id=key, action="check", run="R1", output="q", against="M1")
    assert lab("record", actor="agent:x", **c).status != "completed"
    got = lab("record", actor="agent:x", action="source", kind="paper", title="T", ref="doi:1",
              read=True)  # fmt: skip
    assert not out(got)["data"]["source"]["read"]


def test_a_tainted_investigation_cannot_search_without_asking(tmp_path, monkeypatch):
    from vector.api.app import build_context
    from vector.kernel.config import load_settings
    from vector.tools import web

    def never(*_a, **_k):
        raise AssertionError("nothing may leave the computer")

    monkeypatch.setattr(web, "search_scholarly", never, raising=False)
    ctx = build_context(load_settings(profile="test", data_dir=str(tmp_path / "data"),
                                      scholarly_providers=["openalex"]))  # fmt: skip

    async def go():
        first = await ctx.tools.submit("lab.model", {"model": "a=1"}, actor="system:core")
        rec = await ctx.tools.submit(
            "lab.investigate", {"question": "Which query is this?", "model": "a=1",
                                "literature": True},
            actor="system:core", derived_from=[first.id])  # fmt: skip
        assert rec.status == "awaiting_approval"
        from vector.tools.service import parse_actor

        ctx.guardian.resolve(rec.approval_id, True, by=parse_actor("user:owner"))
        return await ctx.tools.execute_approved(rec.id, by="user:owner")

    rec = asyncio.run(go())
    assert "could not run" in out(rec)["text"]
    (search,) = ctx.tools.history(tool_id="web.search_scholarly")
    assert search.tainted and search.status == "expired", (
        search.status,
        search.error,
    )  # and no question is left behind
    assert not ctx.guardian.pending()
    ctx.close()


def test_cancelling_an_investigation_stops_its_study(ctx):
    slow = "a=0.1\ndx/dt=sin(400*t)*a-x\nx(0)=1"
    args = {"question": "How does it end?", "model": slow, "end": 30, "kind": "scatter",
            "factors": [{"name": "a", "low": 0, "high": 1}], "outputs": [{"name": "x"}],
            "seconds": 100}  # fmt: skip

    async def go():
        work = asyncio.ensure_future(
            ctx.tools.submit("lab.investigate", args, actor="user:owner"))  # fmt: skip
        for _ in range(200):
            await asyncio.sleep(0.05)
            if ctx.tools.history(tool_id="lab.study", statuses=["running"]):
                break
        (top,) = ctx.tools.history(tool_id="lab.investigate", statuses=["running"])
        ctx.tools.cancel(top.id, by="user:owner")
        await work
        for _ in range(40):
            await asyncio.sleep(0.05)
            (inner,) = ctx.tools.history(tool_id="lab.study")
            if inner.status != "running":
                break
        return inner

    assert asyncio.run(go()).status == "cancelled"


def test_a_cancelled_study_of_plain_equations_stops():
    from types import SimpleNamespace

    from vector.tools import ToolError
    from vector.tools.lab import Rig, StudyArgs

    a = StudyArgs(model="a=1\nb=a", factors=[{"name": "a", "low": 0, "high": 1}],
                  outputs=[{"name": "b"}])  # fmt: skip
    rig = Rig(a, SimpleNamespace(cancel=asyncio.Event()))
    rows, seen = [{"a": 1.0}] * 5, []
    asyncio.run(rig.many(rows, ["b"], time.monotonic() + 9, seen.append))
    rig.ctx.cancel.set()
    with pytest.raises(ToolError, match="cancelled"):
        asyncio.run(rig.many(rows, ["b"], time.monotonic() + 9, seen.append))
    assert len(seen) == 5


def test_two_background_studies_wait_for_each_other(client, auth):
    body = {"tool": "study", "args": {"model": BEAM, "factors": [H], "outputs": [{"name": "d"}]}}
    keys = [client.post("/api/v1/lab/jobs", json=body, headers=auth).json()["id"]
            for _ in range(3)]  # fmt: skip
    for _ in range(200):
        got = [client.get(f"/api/v1/lab/jobs/{k}", headers=auth).json()["status"] for k in keys]
        if set(got) == {"succeeded"}:
            break
        time.sleep(0.1)
    assert got == ["succeeded"] * 3


def test_report_cannot_load_or_link_anything(lab, client, auth):
    bad = "![x](https://evil.example/p.png) [go](javascript:1) \u202e<img src=x>"
    key = out(lab("record", action="create", question=bad))["data"]["id"]
    r = client.get(f"/api/v1/lab/investigations/{key}", headers=auth).json()["report"]
    assert "![" not in r and "](" not in r.replace("\\](", "") and "<img" not in r
    assert "\u202e" not in r
    assert client.get(f"/api/v1/lab/investigations/{key}").status_code in (401, 403)


def test_only_the_owner_measures(lab, client, ctx, auth):
    key = out(lab("record", action="create", question="How warm does it get?"))["data"]["id"]
    m = {"id": key, "what": "T", "value": 41.2, "unit": "°C", "how": "thermometer, 3 readings"}
    assert ctx.tools.registry.get("lab.measure") is None  # no tool: no model can call it
    assert client.post("/api/v1/lab/measurements", json=m).status_code in (401, 403)
    for bad in ({**m, "how": ""}, {**m, "id": "inv_none"}):
        assert client.post("/api/v1/lab/measurements", json=bad, headers=auth).status_code == 422
    got = client.post("/api/v1/lab/measurements", json=m, headers=auth)
    assert got.status_code == 201 and got.json()["state"]["measurements"][0]["value"] == 41.2


def test_broken_model_and_missing_search_are_told(lab):
    o = out(lab("investigate", question="broken model?", model="a=0\nb=1/a", literature=True))
    assert "The model failed" in o["text"] and "Research left out" in o["text"]
    assert o["data"]["state"]["failures"] and "not repaired" in o["data"]["standing"]


def test_capabilities():
    assert CAPABILITIES["lab.compute"].min_risk == Risk.R0
    assert CAPABILITIES["lab.write"].min_risk == Risk.R1
    from vector.core.toolplan import PLANNER_TOOLS

    assert "lab.record" not in PLANNER_TOOLS


def test_rest_jobs_and_resources(client, auth):
    c = client
    assert c.get("/api/v1/lab/resources").status_code in (401, 403)
    r = c.get("/api/v1/lab/resources", headers=auth).json()
    assert r["cores"] >= 1 and r["memory_mb"] > 0 and r["rules"]
    body = {
        "tool": "study",
        "args": {"model": BEAM, "factors": [H], "outputs": [{"name": "d"}]},
    }
    j = c.post("/api/v1/lab/jobs", json=body, headers=auth)
    assert j.status_code == 202
    for _ in range(100):
        got = c.get(f"/api/v1/lab/jobs/{j.json()['id']}", headers=auth).json()
        if got["status"] in ("succeeded", "failed"):
            break
        time.sleep(0.05)
    assert got["status"] == "succeeded" and "falls with h" in got["output"]["text"]
    slow = {"tool": "study", "args": {
        "model": "a=0.1\n" + "dx/dt=sin(400*t)*a-x\nx(0)=1", "end": 5000, "kind": "scatter",
        "factors": [{"name": "a", "low": 0, "high": 1}], "outputs": [{"name": "x"}],
        "runs": 20000, "seconds": 200}}  # fmt: skip
    key = c.post("/api/v1/lab/jobs", json=slow, headers=auth).json()["id"]
    time.sleep(0.5)
    t = time.monotonic()
    assert c.delete(f"/api/v1/lab/jobs/{key}", headers=auth).json()["status"] == "cancelled"
    took = time.monotonic() - t
    last = client.app.state.ctx.tools.history(tool_id="lab.study", limit=1)[0] if hasattr(
        client.app.state, "ctx") else None  # fmt: skip
    assert took < 3, last
    assert c.post("/api/v1/lab/jobs", json={"tool": "record"}, headers=auth).status_code == 422
    # through the family route, and gone after deleting
    made = c.post("/api/v1/lab/record", headers=auth,
                  json={"action": "create", "question": "Does it work?"}).json()  # fmt: skip
    key = made["output"]["data"]["id"]
    assert c.delete(f"/api/v1/lab/investigations/{key}", headers=auth).status_code == 200
    assert c.delete(f"/api/v1/lab/investigations/{key}", headers=auth).status_code == 404


@pytest.mark.parametrize(
    ("text", "tool", "args"),
    [
        ("dx/dt = -0.5*x, x(0) = 10, until t = 20", "model",
         {"model": "dx/dt = -0.5*x\nx(0) = 10", "end": 20.0}),
        ("Simulate: dT/dt = -k*(T-20); k = 0.1; T(0) = 90; for 30 seconds", "model",
         {"model": "dT/dt = -k*(T-20)\nk = 0.1\nT(0) = 90", "end": 30.0}),
        ("حاكِ dx/dt = -x\nx(0)=٥\nحتى ٤", "model", {"model": "dx/dt = -x\nx(0)=5", "end": 4.0}),
        ("Run the benchmarks", "benchmarks", {}),
        ("Compare your models with published values", "benchmarks", {}),
        ("Which fields can you calculate in?", "fields", {}),
        ("ما المجالات التي تغطيها؟", "fields", {}),
        ("ما المجالات التي يمكنك الحساب فيها؟", "fields", {}),
        ("شغّل الاختبارات المرجعية", "benchmarks", {}),
    ],
)  # fmt: skip
def test_chat(text, tool, args):
    got = read_intent(text)
    assert got is not None and got.tool_id == f"lab.{tool}" and got.arguments == args


@pytest.mark.parametrize(
    "text",
    [
        "dx/dt = -0.5*x",  # no start value
        "dx/dt = -x, x(0)=1, and tell me about the history of decay",
        "What does dx/dt = 3 mean?",
        "What is a benchmark?",
        "Which magnetic fields can you name?",
    ],
)
def test_chat_leaves_the_rest_to_the_core(text):
    got = read_intent(text)
    assert got is None or not got.tool_id.startswith("lab.")


def test_every_tool_is_registered(ctx):
    for k in ARGS:
        assert ctx.tools.registry.get(f"lab.{k}") is not None


def test_only_the_same_check_closes_a_failure(lab):
    """The review of Directive #8 closed a failure with a check of an input."""
    m = "F=100\nk=50\nd=F/k\ns=F*3"
    o = out(lab("investigate", question="How far does it move?", model=m,
                reference={**REF, "value": 9}))  # fmt: skip
    key, f = o["data"]["id"], o["data"]["state"]["failures"][0]["id"]

    def rec(action, **a):
        return lab("record", id=key, action=action, **a)

    out(rec("analyze", failure=f, text="because"))
    out(rec("repair", failure=f, text="nothing"))
    assert "nothing was changed" in why(rec("run", execution=lab("model", model=m).id, failure=f))
    again = lab("model", model=m.replace("50", "11.11"))
    run = out(rec("run", execution=again.id, failure=f))["data"]["kept"]["id"]
    for output in ("F", "values.F", "k"):
        c = rec("check", run=run, output=output, reference=100, against="S1")
        assert "was put into the model" in why(c)
    # another number, or a wider tolerance, leaves it open
    out(rec("check", run=run, output="s", reference=300, against="S1"))
    got = out(rec("check", run=run, output="d", reference=9, tolerance_pct=90, against="S1"))
    assert got["data"]["standing"] == "failed, not repaired yet"
    got = out(rec("check", run=run, output="d", reference=9, tolerance_pct=REF["tolerance_pct"],
                  against="S1"))  # fmt: skip
    assert got["data"]["standing"] != "failed, not repaired yet"


def _failed(lab, model, value=9):
    """An investigation whose first check failed, and a way to add to it."""
    o = out(lab("investigate", question="How far does it move?", model=model,
                reference={**REF, "value": value}))  # fmt: skip
    key = o["data"]["id"]

    def rec(action, **a):
        return lab("record", id=key, action=action, **a)

    def fix(failure):
        out(rec("analyze", failure=failure, text="because"))
        out(rec("repair", failure=failure, text="changed"))

    return rec, fix, o["data"]["state"]["failures"][0]["id"]


def test_a_crash_does_not_close_the_check_before_it(lab):
    m = "F=100\nk=50\nd=F/k\ns=F*3"
    rec, fix, f = _failed(lab, m)
    fix(f)
    crash = lab("model", model=m.replace("F/k", "F/0"))
    out(rec("run", execution=crash.id, failure=f))
    fix("F2")
    # the first model again would close the crash and leave the check behind
    assert "nothing was changed" in why(rec("run", execution=lab("model", model=m).id,
                                            failure="F2"))  # fmt: skip
    other = lab("model", model=m.replace("50", "49"))
    got = out(rec("run", execution=other.id, failure="F2"))
    assert got["data"]["standing"] == "failed, not repaired yet"
    out(rec("check", run=got["data"]["kept"]["id"], output="s", reference=300, against="S1"))
    r = rec("entry", stage="documentation", label="design", text="report")
    assert "still open" in why(r)


def test_another_model_repairs_nothing(lab):
    key = out(lab("record", action="create", question="What is b?"))["data"]["id"]
    out(lab("record", id=key, action="run", execution=lab("model", model="a=0\nb=1/a").id))
    for a in ("analyze", "repair"):
        out(lab("record", id=key, action=a, failure="F1", text="because"))
    z = lab("model", model="z=1\nq=z*7")
    assert "another model" in why(lab("record", id=key, action="run", execution=z.id, failure="F1"))
    good = lab("model", model="a=2\nb=1/a")
    got = out(lab("record", id=key, action="run", execution=good.id, failure="F1"))
    assert got["data"]["standing"] == "simulated only, not checked"


def test_a_fitted_value_stays_fitted_under_any_reference_and_name(lab):
    m = "F=100\nk=50\nd=F/k"
    rec, fix, f = _failed(lab, m)
    fix(f)
    new = m.replace("k=50", "k=11.111111") + "\nway=d*1"
    run = out(rec("run", execution=lab("model", model=new).id, failure=f))["data"]["kept"]["id"]
    for output, ref in (("d", 9), ("d", 9.001), ("way", 9.002)):
        got = out(rec("check", run=run, output=output, reference=ref, tolerance_pct=1,
                      against="S1"))  # fmt: skip
        assert got["data"]["kept"]["fitted"], (output, ref)
        assert "not checked independently" in got["data"]["standing"]


def test_what_was_put_in_cannot_be_checked_under_another_name(lab):
    key = out(lab("record", action="create", question="What does it show?"))["data"]["id"]
    s = out(lab("record", action="source", title="Book", ref="p. 1", kind="textbook"))
    out(lab("record", id=key, action="cite", source=s["data"]["source"]["key"]))
    study_args = dict(kind="sweep", model="F=100\ny=2*F",
                      factors=[{"name": "F", "low": 50, "high": 150}],
                      outputs=[{"name": "F"}, {"name": "y"}])  # fmt: skip
    for r, output, ref in (
        (lab("model", model="F=100\nf2=F"), "f2", 100),
        (lab("model", model="dx/dt=-x\nx(0)=5"), "x.most", 5),
        (lab("study", **study_args), "F", 100),
        (lab("study", **study_args), "runs", 41),
    ):
        run = out(lab("record", id=key, action="run", execution=r.id))["data"]["kept"]["id"]
        c = lab("record", id=key, action="check", run=run, output=output, reference=ref,
                against="S1")  # fmt: skip
        assert "put into the model" in why(c) or "no output" in why(c)
    good = lab("record", id=key, action="check", run="R3", output="y", reference=200, against="S1")
    assert out(good)["data"]["kept"]["passed"]


def test_both_readings_of_a_time_unit(lab):
    o = out(lab("model", model="R=1000\nC=1e-6\ndq/dt=-q/(R*C)\nq(0)=1", end=5, unit="ms"))
    assert o["data"]["in_seconds"]["final"]["q"] == pytest.approx(math.exp(-5), rel=1e-6)
    assert "0.006738" in o["text"] and "do not say in which unit" in o["text"]


def test_todays_value_and_names_of_constants(lab):
    args = dict(kind="limits", outputs=[{"name": "y", "most": 1000}])
    o = out(lab("study", model="F=100\ny=2*F", factors=[{"name": "F", "low": 200, "high": 900}],
                **args))  # fmt: skip
    assert "F (now 100): up to 500 (+400 %), then y breaks" in o["text"]
    # a value that follows from others is no setting
    f = [{"name": "r", "low": 1, "high": 400}]
    assert "no given value" in why(lab("study", model="R=100\nr=2*R\ny=r+1", factors=f, **args))
    assert "R has no value" in why(lab("model", model="V=10\nI=V/R"))
    assert "Taken as known: g0 = 9.807" in out(lab("model", model="v=sqrt(2*g0*5)"))["text"]


def test_whole_numbers_stay_whole_in_a_study(lab):
    f = [{"name": "sun", "low": 17.5, "high": 21.2}]
    o = out(
        lab(
            "study",
            tool="actuator.planetary",
            args={"sun": 18, "planet": 18},
            factors=f,
            outputs=[{"name": "ratio"}],
        )
    )
    assert o["data"]["result"]["x"] == [18, 19, 20, 21]


def test_no_break_is_a_result(lab):
    o = out(lab("study", kind="limits", model="F=100\nh=5\ny=2*F",
                factors=[{"name": "F", "low": 50, "high": 900}, {"name": "h", "low": 1, "high": 9}],
                outputs=[{"name": "y", "most": 1000}]))  # fmt: skip
    assert "h (now 5)" in o["text"] and "no break found in" in o["text"]


def test_a_result_that_equals_an_input_can_be_checked(lab):
    for model, output, ref in (
        ("V=20\nR1=10\nR2=10\nVout=V*R2/(R1+R2)", "Vout", 10),
        ("k=100\nm=1\ndx/dt=v\ndv/dt=(100-k*x-20*v)/m\nx(0)=0\nv(0)=0", "x", 1),
    ):
        o = out(lab("investigate", question="What comes out?", model=model,
                    reference={**REF, "output": output, "value": ref}))  # fmt: skip
        assert o["data"]["standing"] == "checked against a published value", model
    # an input under another name or in another unit is still an input, and the work is kept
    for line in ("f2=F*1.000001", "f2=F/1000", "f2=F+0", "a=F\nf2=a*1"):
        o = out(lab("investigate", question="What comes out?", model=f"F=100\n{line}",
                    reference={**REF, "output": "f2", "value": 100}))  # fmt: skip
        assert "Not checked: f2 is a number that was put" in o["text"]
        assert o["data"]["standing"] == "simulated only, not checked"


def test_a_fitted_value_in_another_unit_stays_fitted(lab):
    m = "F=100\nk=50\nd=F/k"
    rec, fix, f = _failed(lab, m)
    fix(f)
    new = m.replace("k=50", "k=11.111111") + "\nu=1000\ndm=d/1000\ndu=d/u\ne=F/k\nw=d^2"
    run = out(rec("run", execution=lab("model", model=new).id, failure=f))["data"]["kept"]["id"]
    for output, ref, fitted in (("dm", 0.009, 1), ("du", 0.009, 1), ("e", 9, 1), ("w", 81, 0)):
        got = out(rec("check", run=run, output=output, reference=ref, tolerance_pct=1,
                      against="S1"))  # fmt: skip
        assert got["data"]["kept"]["fitted"] == bool(fitted), output


def test_a_wrongly_typed_reference_can_be_corrected(lab):
    rec, _, f = _failed(lab, "F=100\nk=50\nd=F/k", 20)
    assert "same reference" in why(rec("correct", failure=f, reference=20, text="typo"))
    assert "say what was wrong" in why(rec("correct", failure=f, reference=2))
    got = out(rec("correct", failure=f, reference=2, text="a digit too many"))["data"]
    assert got["standing"] == "agrees with a reference that was corrected after the check failed"
    # both values stay in the record, and it is no validation
    kept = out(lab("records", id=got["id"]))["data"]["state"]
    assert [c["reference"] for c in kept["checks"]] == [20, 2]
    assert "from 20 to 2: a digit too many" in kept["failures"][0]["change"]
    ok = dict(stage="validation", label="validated", text="agrees", sources=["S1"], refs=["C2"])
    assert rec("entry", **ok).status == "failed"
    assert "no open check" in why(rec("correct", failure=f, reference=3, text="again"))


def test_marks_follow_the_value(lab):
    """Neither checking again nor a new name turns a corrected or fitted value into evidence."""
    rec, _, f = _failed(lab, "F=100\nd=F/50\ns=F*3", 9)
    out(rec("correct", failure=f, reference=2, text="typo"))
    again = out(rec("check", run="R1", output="d", reference=2, against="S1"))["data"]
    assert again["standing"].startswith("agrees with a reference that was corrected")
    rec, _, f = _failed(lab, "F=100\nk=50\nd=F/k", 9)
    out(rec("analyze", failure=f, text="load too small"))
    out(rec("repair", failure=f, text="load raised"))
    out(rec("run", execution=lab("model", model="F=450\nk=50\nd=F/k").id, failure=f))
    out(rec("check", run="R2", output="d", reference=9, tolerance_pct=1, against="S1"))
    out(rec("run", execution=lab("model", model="F=450\nk=50\ndelta=F/k").id))
    got = out(rec("check", run="R3", output="delta", reference=9, against="S1"))["data"]
    assert (
        got["standing"]
        == "agrees after a repair that aimed at this value, not checked independently"
    )


@pytest.mark.parametrize(("model", "output", "value"), [
    ("dx/dt=0\nx(0)=5", "x", 5), ("dx/dt=0*x\nx(0)=5\ny=x", "y", 5),
    ("F=100\nf=max(F,0)", "f", 100), ("L=2\ninch=L*39.37007874", "inch", 78.74),
])  # fmt: skip
def test_inputs_in_disguise_are_no_results(lab, model, output, value):
    ref = dict(output=output, value=value, title="book", ref="p. 1")
    got = lab("investigate", question="How much is it?", model=model, reference=ref)
    assert "Not checked" in out(got)["text"]


def test_a_state_that_moves_late_was_calculated():
    from vector.tools.lab import _made_of

    text = "P=3; dW/dt=P if t>5 else 0; dx/dt=0; W(0)=0; x(0)=5"
    ends = {"W": 15.0, "W.most": 15.0, "W.least": 0.0, "x": 5.0, "x.most": 5.0, "x.least": 5.0}
    given, _ = _made_of(text, ends, {"W": 0.0, "x": 5.0})
    assert "W" not in given and {"P", "x"} <= set(given)


def test_a_study_says_what_the_solver_missed_instead_of_a_number(lab):
    model = "a = 1\ndQ/dt = a*exp(5000*(cos(2*pi*(t + 0.5)) - 1))\nQ(0) = 0"
    assert "Do not rely on these numbers" in out(lab("model", model=model, end=650))["text"]
    study = {"model": model, "end": 650, "kind": "scatter", "outputs": [{"name": "Q"}]}
    study["factors"] = [{"name": "a", "low": 0.9, "high": 1.1}]
    rec = lab("study", **study)
    assert rec.status == "failed" and "passed over" in str(rec.error)


def test_a_study_counts_every_heartbeat(lab):
    model = "q = 400\ndV/dt = q*max(0, sin(2*pi*t/0.8))^2\nV(0) = 0"
    d = out(lab("study", model=model, end=80, kind="sweep", outputs=[{"name": "V"}],
                factors=[{"name": "q", "low": 300, "high": 500}]))["data"]  # fmt: skip
    assert d["base"]["V"] == pytest.approx(8000, rel=2e-3)
