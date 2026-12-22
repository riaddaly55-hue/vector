"""Forge tools through the tool service and REST routes (Guardian-gated; artifacts served
read-only from the store)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

import pytest

from vector.guardian.models import CAPABILITIES, Risk
from vector.tools import builtin_tools

cad = pytest.mark.skipif(
    importlib.util.find_spec("cadquery") is None, reason="forge extra (CadQuery) not installed"
)


def test_forge_tools_are_registered_with_a_guardian_risk_class() -> None:
    tools = {t.definition.id: t.definition for t in builtin_tools()}
    for tid in (
        "forge.materials",
        "forge.cad_part",
        "forge.cad_assembly",
        "forge.fea",
        "forge.optimize",
        "forge.multibody",
        "forge.save_artifact",
    ):
        assert tid in tools
        assert "forge.compute" in tools[tid].required_capabilities
    assert tools["forge.save_artifact"].risk == 1
    assert "fs.write" in tools["forge.save_artifact"].required_capabilities
    assert tools["forge.cad_assembly"].risk == 0
    assert tools["forge.fea"].risk == 0
    assert tools["forge.optimize"].risk == 0
    assert tools["forge.multibody"].risk == 0
    assert CAPABILITIES["forge.compute"].min_risk == Risk.R0


def test_materials_route_get_and_select(client: Any, auth: dict[str, str]) -> None:
    st = client.get("/api/v1/forge/status", headers=auth).json()
    assert st["materials"] >= 50 and "robot_arm" in st["templates"]
    r = client.post(
        "/api/v1/forge/materials", headers=auth, json={"action": "get", "material": "al6061-t6"}
    )
    assert r.status_code == 200, r.text
    out = r.json()["output"]
    assert out["data"]["material"]["density_kg_m3"] == 2700
    assert out["data"]["material"]["source_text"]
    assert "density 2700 kg/m³" in out["text"] and "E 68.9 GPa" in out["text"]
    assert "typical values; source" in out["text"]
    sel = client.post(
        "/api/v1/forge/materials",
        headers=auth,
        json={"action": "select", "index": "stiff_light_beam", "categories": ["metal"]},
    ).json()["output"]
    assert sel["data"]["ranked"]
    missing = client.post(
        "/api/v1/forge/materials", headers=auth, json={"action": "get", "material": "unobtanium"}
    ).json()
    assert missing["execution"]["status"] == "failed"


def test_artifact_route_rejects_bad_names(client: Any, auth: dict[str, str]) -> None:
    for job, name in (
        ("fj_0000000000000000", "x.step"),
        ("..", "etc"),
        ("fj_0000000000000000", "..%2Fsecret"),
        ("nope", "result.json"),
    ):
        r = client.get(f"/api/v1/forge/artifacts/{job}/{name}", headers=auth)
        assert r.status_code == 404
    assert client.get("/api/v1/forge/status").status_code == 401


@cad
def test_assembly_route_template_artifacts_and_save(
    client: Any, auth: dict[str, str], workspace: Path
) -> None:
    r = client.post(
        "/api/v1/forge/cad/assembly",
        headers=auth,
        json={"template": "two_bar_linkage", "sweep_samples": 3},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["execution"]["status"] == "completed", body
    out = body["output"]
    assert out["verdict"] == "verified"
    assert all("mesh" not in p for p in out["data"]["parts"].values())  # meshes stay out
    job = out["data"]["job"]
    names = {a["name"] for a in out["artifacts"]}
    assert {"two_bar_linkage.step", "result.json"} <= names
    full = client.get(f"/api/v1/forge/artifacts/{job}/result.json", headers=auth)
    assert full.status_code == 200
    assert full.headers["content-security-policy"].startswith("sandbox")
    assert all(p["mesh"]["positions_b64"] for p in full.json()["parts"].values())
    step = client.get(f"/api/v1/forge/artifacts/{job}/two_bar_linkage.step", headers=auth)
    assert step.status_code == 200 and b"ISO-10303-21" in step.content[:200]
    assert "attachment" in step.headers["content-disposition"]

    saved = client.post(
        "/api/v1/forge/artifacts/save",
        headers=auth,
        json={"job": job, "name": "two_bar_linkage.step", "path": "linkage.step"},
    ).json()
    assert saved["execution"]["status"] == "completed", saved
    assert (workspace / "linkage.step").read_bytes() == step.content
    again = client.post(
        "/api/v1/forge/artifacts/save",
        headers=auth,
        json={"job": job, "name": "two_bar_linkage.step", "path": "linkage.step"},
    ).json()
    assert again["execution"]["status"] != "completed"  # never overwrites
    wrong = client.post(
        "/api/v1/forge/artifacts/save",
        headers=auth,
        json={"job": job, "name": "two_bar_linkage.step", "path": "linkage.sh"},
    ).json()
    assert wrong["execution"]["status"] != "completed"


@cad
def test_assembly_route_rejects_both_or_neither(client: Any, auth: dict[str, str]) -> None:
    r = client.post("/api/v1/forge/cad/assembly", headers=auth, json={}).json()
    assert r["execution"]["status"] == "failed"
    bad = client.post(
        "/api/v1/forge/cad/assembly",
        headers=auth,
        json={"template": "robot_arm", "params": {"no_such_param": 1}},
    ).json()
    assert bad["execution"]["status"] == "failed"


def test_core_recognises_generic_forge_requests_only() -> None:
    from vector.core.engines import read_intent

    arm = read_intent("Design a robot arm assembly and export it to STEP")
    assert arm and arm.tool_id == "forge.cad_assembly" and arm.arguments["template"] == "robot_arm"
    link = read_intent("صمم وصلة بقضيبين")
    assert link and link.arguments["template"] == "two_bar_linkage"
    mat = read_intent("material properties of Ti-6Al-4V")
    assert mat and mat.tool_id == "forge.materials"
    assert read_intent("the robot arm is broken") is None  # no design verb
    assert read_intent("design an exoskeleton knee joint") is None  # no project presets


def test_material_lookup_tolerates_spelling() -> None:
    from vector.forge import materials

    assert materials.get("Ti-6Al-4V").id == "ti6al4v"  # type: ignore[union-attr]
    assert materials.get("aluminium 6061-T6").id == "al6061-t6"  # type: ignore[union-attr]
    assert materials.get("steel 4340").id == "steel-4340"  # type: ignore[union-attr]
    assert materials.get("unobtanium") is None


def test_core_recognises_generic_fea_benchmarks_only() -> None:
    from vector.core.engines import read_intent

    st = read_intent("Run an FEA of a cantilever beam")
    assert st and st.tool_id == "forge.fea"
    assert st.arguments == {"analysis": "static", "template": "cantilever"}
    modal = read_intent("What are the natural frequencies of a cantilever?")
    assert modal and modal.arguments["analysis"] == "modal"
    plate = read_intent("stress concentration of a plate with a hole")
    assert plate and plate.arguments["template"] == "plate_with_hole"
    ar_modal = read_intent("ما الترددات الطبيعية لعارضة كابولية؟")
    assert ar_modal and ar_modal.arguments["analysis"] == "modal"
    ar = read_intent("حلل الإجهاد في عارضة كابولية")
    assert ar and ar.tool_id == "forge.fea" and ar.arguments["template"] == "cantilever"
    le1 = read_intent("Run the NAFEMS LE1 benchmark")
    assert le1 and le1.arguments == {"analysis": "static", "template": "nafems_le1"}
    ar_le1 = read_intent("شغّل اختبار الغشاء الإهليلجي")
    assert ar_le1 and ar_le1.arguments["template"] == "nafems_le1"
    assert read_intent("NAFEMS LE1 in aluminium") is None  # the benchmark material is fixed
    assert read_intent("the sale 1 week ago") is None
    # independent review: other NAFEMS tests, a bare "le-1", questions and LE1 variants with
    # their own settings are not silently run as the LE1 defaults
    for text in (
        "What is NAFEMS?",
        "Run NAFEMS LE10 thick plate",
        "NAFEMS FV32 benchmark",
        "set le-1 flag",
        "NAFEMS LE1 with a 50 mm mesh",
        "NAFEMS LE1 modal analysis",
        "explain stress concentration",
        "ما هو تركيز الإجهاد؟",
    ):
        assert read_intent(text) is None, text
    eig = read_intent("eigenfrequencies of a cantilever")
    assert eig and eig.arguments["analysis"] == "modal"
    ar_modes = read_intent("أنماط الاهتزاز لعارضة كابولية")
    assert ar_modes and ar_modes.arguments["analysis"] == "modal"
    # own numbers or a named material: the planner fills the parameters instead
    assert read_intent("stress in a 300 mm cantilever with a 2 kN tip load") is None
    assert read_intent("FEA of an aluminium cantilever") is None
    assert read_intent("the cantilever looks nice") is None  # no analysis asked
    assert read_intent("stress analysis of an exoskeleton strut") is None  # no project presets


def test_core_recognises_generic_optimization_benchmarks_only() -> None:
    from vector.core.engines import read_intent

    cases = {
        "Optimize the three-bar truss": {"kind": "truss", "truss": {"benchmark": "three_bar"}},
        "minimum-weight sizing of the 10-bar truss": {
            "kind": "truss",
            "truss": {"benchmark": "ten_bar"},
        },
        "Topology optimization of a cantilever": {
            "kind": "topology",
            "topology": {"problem": "cantilever"},
        },
        "topology optimisation of the MBB beam": {
            "kind": "topology",
            "topology": {"problem": "mbb"},
        },
        "topology optimization of a tie bar": {
            "kind": "topology",
            "topology": {"problem": "tie_bar", "nelx": 60, "nely": 30, "volume_fraction": 0.3},
        },
        "Size the cantilever height for a deflection limit": {"kind": "fea_sizing"},
        "حسّن جمالون بثلاثة قضبان لأقل وزن": {"kind": "truss", "truss": {"benchmark": "three_bar"}},
        "تحسين طوبولوجي لعارضة كابولية": {
            "kind": "topology",
            "topology": {"problem": "cantilever"},
        },
    }
    for text, args in cases.items():
        got = read_intent(text)
        assert got and got.tool_id == "forge.optimize" and got.arguments == args, text
    for text in (
        "what is topology optimization? explain",
        "topology optimization",  # no benchmark named
        "optimize a 3-bar truss with 5 kN loads",  # own numbers: the planner
        "optimize my aluminium bracket",
        "optimize the exoskeleton frame",  # no project presets
        "what size is the truss",
        # security audit: questions about the method are for the model, not a run
        "what is topology optimization of a beam?",
        "how does topology optimization of a cantilever work?",
        "tell me about the ten-bar truss sizing",
        "حسن جمالون بثلاثة قضبان",
        # independent review: more questions, and "topology" without an optimization word
        "What is topology optimization of an MBB beam?",
        "what size is the ten-bar truss?",
        "topology of a tie rod joint",  # حسن without the shadda is "good" / a name
    ):
        assert read_intent(text) is None, text
    # an FEA request is still an FEA request
    fea_req = read_intent("Run an FEA of a cantilever beam")
    assert fea_req and fea_req.tool_id == "forge.fea"


@pytest.mark.skipif(importlib.util.find_spec("scipy") is None, reason="SciPy not installed")
def test_optimize_route_runs_the_three_bar_truss(client: Any, auth: dict[str, str]) -> None:
    r = client.post(
        "/api/v1/forge/optimize",
        headers=auth,
        json={"kind": "truss", "truss": {"benchmark": "three_bar"}, "profile": "quick"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["execution"]["status"] == "completed", body
    out = body["output"]
    assert out["verdict"] == "verified"
    assert abs(out["data"]["reference"]["difference_pct"]) < 0.01
    assert "truss sizing" in out["text"]
    topo = client.post(
        "/api/v1/forge/optimize",
        headers=auth,
        json={
            "kind": "topology",
            "topology": {"problem": "tie_bar", "nelx": 30, "nely": 15, "volume_fraction": 0.4},
        },
    ).json()["output"]
    # the image and the iteration history are served to the HUD, not to the model
    assert "density" not in topo["data"] and "history" not in topo["data"]
    assert any(a["name"] == "result.json" for a in topo["artifacts"])
    bad = client.post(
        "/api/v1/forge/optimize", headers=auth, json={"kind": "topology", "topology": {"nelx": 3}}
    ).json()["execution"]
    # the spec is checked before the worker starts; the execution records the refusal
    assert bad["status"] == "failed" and "invalid_input" in str(bad["error"])
    unknown = client.post("/api/v1/forge/optimize", headers=auth, json={"kind": "shape"})
    assert unknown.status_code == 422


fea = pytest.mark.skipif(
    importlib.util.find_spec("gmsh") is None
    or importlib.util.find_spec("cadquery") is None
    or __import__("shutil").which("ccx") is None,
    reason="forge extra (gmsh, CadQuery) or CalculiX not installed",
)


@fea
def test_fea_route_runs_the_cantilever_benchmark(client: Any, auth: dict[str, str]) -> None:
    r = client.post(
        "/api/v1/forge/fea",
        headers=auth,
        json={"template": "cantilever", "convergence": False, "profile": "quick"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["execution"]["status"] == "completed", body
    out = body["output"]
    assert out["verdict"] == "verified"
    ref = out["data"]["reference"]
    assert abs(ref["difference_pct"]) <= ref["tolerance_pct"]
    assert "display" not in out["data"]  # the mesh is served to the HUD, not to the model
    assert out["data"]["mesh"]["nodes"] > 1000  # mesh statistics stay for the planner
    assert "Timoshenko" in out["text"] or "closed form" in out["text"]
    bad = client.post(
        "/api/v1/forge/fea", headers=auth, json={"template": "cantilever", "modes": 0}
    )
    assert bad.status_code == 422


@pytest.mark.skipif(
    importlib.util.find_spec("mujoco") is None, reason="forge extra (MuJoCo) not installed"
)
def test_multibody_route_runs_a_benchmark(client: Any, auth: dict[str, str]) -> None:
    st = client.get("/api/v1/forge/status", headers=auth).json()
    assert st["multibody_available"] is (st["opt_available"])
    if not st["multibody_available"]:
        pytest.skip("the forge worker needs CadQuery in this build")
    r = client.post(
        "/api/v1/forge/multibody",
        headers=auth,
        json={"kind": "benchmark", "benchmark": {"name": "slider_crank"}},
    )
    assert r.status_code == 200, r.text
    out = r.json()["output"]
    assert out["verdict"] == "verified"
    assert "display" not in out["data"]  # the trajectory stays in result.json
    assert "max piston position error" in out["text"]
    job = out["data"]["job"]
    full = client.get(f"/api/v1/forge/artifacts/{job}/result.json", headers=auth).json()
    assert full["display"]["frames"] and full["engines"]["mujoco"]
    bad = client.post(
        "/api/v1/forge/multibody",
        headers=auth,
        json={"kind": "model", "model": {"bodies": [{"name": "x<y"}]}},
    )
    assert bad.status_code == 200 and bad.json()["execution"]["status"] == "failed"
