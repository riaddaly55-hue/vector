"""Virtual laboratory (Directive #8): tools, investigations, jobs and chat rules."""

import asyncio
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
    assert got["data"]["kept"]["passed"]
    c = got["data"]["kept"]["id"]
    out(
        rec(
            "entry",
            stage="validation",
            label="validated",
            text="agrees now",
            refs=[c],
            sources=["S1"],
        )
    )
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
    assert time.monotonic() - t < 5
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
