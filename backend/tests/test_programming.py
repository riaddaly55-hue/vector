"""Programming Intelligence V0 (Day 16). Offline and deterministic.

Library tests drive ``vector.programming`` with in-memory snapshots of small synthetic
projects. Integration tests write the same projects into a temporary workspace and go through
the tool service, Guardian, SQLite, the API, agents, memory and research. Nothing here runs
the analysed code: the engine never executes, imports or writes it.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Any

import pytest

from tests.test_core import make_rig
from tests.test_research import QUESTION, add_project, make
from tests.test_tools import make_env
from vector.api.app import planning_tools
from vector.persistence import Database
from vector.programming import NOT_EXECUTED, TOOL_IDS, analysis, diagnose, patch, project
from vector.programming import report as prog_report
from vector.programming import verify as prog_verify
from vector.programming.model import Snapshot, SourceFile
from vector.programming.secrets import clean, scan
from vector.programming.understand import interpret
from vector.tools import ProgrammingService, ToolContext, ToolError
from vector.tools.programming import read_snapshot

MIGRATIONS = Path(__file__).resolve().parents[1] / "src/vector/persistence/migrations"
SECRET = "hunter2hunter2"

FILES: dict[str, str] = {
    "pyproject.toml": '[project]\nname = "shop"\ndependencies = ["requests>=2"]\n'
    '[project.scripts]\nshop = "shop.cli:main"\n[tool.pytest.ini_options]\n'
    'testpaths=["tests"]\n[tool.mypy]\nstrict = true\n',
    "shop/__init__.py": "",
    "shop/cart.py": "from shop.pricing import price_of\n\n\n"
    "def total(items, tax):\n    return sum(price_of(i) for i in items) * (1 + tax)\n\n\n"
    'def find(items, name):\n    for i in items:\n        if i["name"] == name:\n'
    "            return i\n    return None\n\n\n"
    "def label(items, name):\n    item = find(items, name)\n    return item.upper()\n\n\n"
    "def count(items):\n    return len(itemz)\n",
    "shop/pricing.py": 'import os\nimport yaml\n\nPRICES = {"apple": 2}\n\n\n'
    'def price_of(item, discount):\n    return PRICES[item["name"]] - discount\n',
    "shop/cli.py": "from shop.cart import total\n\n\ndef main():\n"
    '    print(total([{"name": "apple"}], 0.1))\n\n\nif __name__ == "__main__":\n    main()\n',
    "shop/api.py": "from fastapi import FastAPI\nfrom shop.cart import total\napp = FastAPI()\n\n"
    '@app.get("/total")\ndef get_total():\n    return {"total": total([], 0)}\n',
    "shop/config.yaml": f"db:\n  password: {SECRET}\n  host: localhost\n",
    "tests/test_cart.py": "from shop.cart import total, count\n\n\n"
    "def test_total():\n    assert total([], 0) == 0\n",
    "web/package.json": json.dumps(
        {
            "name": "web",
            "scripts": {"test": "vitest run", "typecheck": "tsc --noEmit"},
            "dependencies": {"react": "^18"},
        }
    ),
    "web/src/main.tsx": 'import { render } from "react-dom";\nimport { App } from "./App";\n'
    'export function start(el: any) { render(<App name="x" />, el); }\n',
    "web/src/App.tsx": "export function App({ name }: { name: string }) {\n"
    '  if (name == "") { console.log("empty"); }\n'
    '  return <div className="a">Hello {name} don\'t</div>;\n}\n',
    "web/src/broken.ts": "export function f(a: number) {\n  return (a + 1;\n}\n",
    "README.md": "# Shop\n\nSee [cart](shop/cart.py) and [missing](docs/none.md).\n",
}
TRACE = (
    "Traceback (most recent call last):\n"
    '  File "/srv/app/tests/test_cart.py", line 5, in test_total\n'
    "    count([])\n"
    '  File "/srv/app/shop/cart.py", line 21, in count\n'
    "    return len(itemz)\n"
    "NameError: name 'itemz' is not defined\n"
)
ARITY = (
    "Traceback (most recent call last):\n"
    '  File "/srv/app/shop/cart.py", line 5, in total\n'
    "    return sum(price_of(i) for i in items) * (1 + tax)\n"
    "TypeError: price_of() missing 1 required positional argument: 'discount'\n"
)
NONE_ATTR = (
    "Traceback (most recent call last):\n"
    '  File "/srv/app/shop/cart.py", line 17, in label\n'
    "    return item.upper()\n"
    "AttributeError: 'NoneType' object has no attribute 'upper'\n"
)


def snapshot(files: dict[str, str] = FILES) -> Snapshot:
    s = Snapshot(root=".")
    for p, t in files.items():
        b = t.encode()
        s.files[p] = SourceFile(p, hashlib.sha256(b).hexdigest(), len(b), t)
    return s


def model(files: dict[str, str] = FILES) -> tuple[Snapshot, project.ProjectModel]:
    snap = snapshot(files)
    return snap, project.build(snap)


def write(root: Path, files: dict[str, str] = FILES) -> None:
    for p, t in files.items():
        f = root / p
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(t)


def finfo(m: project.ProjectModel, path: str) -> Any:
    return next(f for f in m.files if f.path == path)


def rules(m: project.ProjectModel, path: str | None = None) -> set[str]:
    return {i.rule for i in m.issues if path is None or i.loc.path == path}


# ---- parsing: Python, TypeScript, JavaScript, data ------------------------------------------


def test_python_parsing_symbols_imports_and_rules() -> None:
    _, m = model()
    cart = finfo(m, "shop/cart.py")
    assert cart.language == "python" and cart.parse_level == "fully_parsed"
    assert cart.module == "shop.cart"
    syms = {s.name: s for s in cart.symbols}
    assert set(syms) == {"total", "find", "label", "count"}
    assert syms["total"].line == 4 and syms["total"].params == ["items", "tax"]
    assert "price_of" in syms["total"].calls
    [imp] = cart.imports
    assert imp.module == "shop.pricing" and imp.resolved == "shop/pricing.py" and not imp.external
    # findings carry their rule, location and basis; nothing is executed
    assert {"PY103"} <= rules(m, "shop/pricing.py")  # unused imports
    undefined = [i for i in m.issues if i.rule == "PY112"]
    assert undefined and undefined[0].loc.line == 21 and "itemz" in undefined[0].message
    _, bm = model({"a.py": "def f(:\n    pass\n"})
    [fi] = bm.files
    # a file that does not parse is not claimed as parsed
    assert fi.parse_level == "textually_inspected"
    [err] = fi.issues
    assert (err.rule, err.severity, err.category, err.loc.line) == ("PY000", "error", "syntax", 1)


def test_typescript_and_javascript_parsing() -> None:
    files = {
        **FILES,
        "web/src/util.js": "const fs = require('fs');\nexport const add = (a, b) => a + b;\n"
        "async function load() { return import('./App'); }\n"
        "module.exports = { add };\n",
        "web/src/types.ts": "export interface User { id: number }\nexport type Id = string;\n"
        "export enum Color { Red }\nconst n = maybe()! / 2;\n",
    }
    _, m = model(files)
    app = finfo(m, "web/src/App.tsx")
    assert app.language == "typescript" and app.parse_level == "partially_parsed"
    assert [s.name for s in app.symbols] == ["App"] and app.symbols[0].exported
    main = finfo(m, "web/src/main.tsx")
    targets = {i.module: i for i in main.imports}
    assert targets["./App"].resolved == "web/src/App.tsx"
    assert targets["react-dom"].external
    util = finfo(m, "web/src/util.js")
    assert util.language == "javascript"
    assert {i.module for i in util.imports} >= {"fs", "./App"}
    assert "add" in {s.name for s in util.symbols}
    types = finfo(m, "web/src/types.ts")
    assert {s.name for s in types.symbols} >= {"User", "Id", "Color"}
    assert not [i for i in types.issues if i.rule in ("SC001", "SC002")]  # x! / 2 is not a regex
    # JSX text with an apostrophe is not a string; the unbalanced file is reported
    assert not [i for i in app.issues if i.rule in ("SC001", "SC002")]
    assert "SC001" in rules(m, "web/src/broken.ts")
    assert "JS100" in rules(m, "web/src/App.tsx")  # == instead of ===
    # Node built-ins are not reported as undeclared packages
    assert not [
        i
        for i in m.issues
        if i.rule == "DEP001" and "'fs'" in i.message and i.loc.path.endswith(".js")
    ]


def test_data_files_and_parse_levels() -> None:
    files = {
        "a.json": '{"x": 1, "x": 2}',
        "tsconfig.json": '{\n  // comment\n  "compilerOptions": {"paths": {"@/*": ["src/*"]}},\n}\n',
        "c.yaml": "a: 1\na: 2\n",
        "d.toml": "[x]\ny = 1\n",
        "e.md": "# T\n\n```py\nunclosed\n",
        "f.txt": "plain text\n",
        "g.bin": "\x00\x01",
    }
    _, m = model(files)
    levels = {f.path: f.parse_level for f in m.files}
    assert levels["a.json"] == "fully_parsed" and levels["d.toml"] == "fully_parsed"
    assert levels["e.md"] == "partially_parsed"
    assert levels["f.txt"] == "textually_inspected"
    assert "DA001" in rules(m, "a.json") and "DA001" in rules(m, "c.yaml")
    assert not rules(m, "tsconfig.json") & {"DA002", "DA003"}  # JSONC is accepted
    assert "MD001" in rules(m, "e.md")
    assert sum(m.parse_levels.values()) == len(m.files)


# ---- structure, dependencies, architecture ---------------------------------------------------


def test_structure_discovery() -> None:
    _, m = model()
    kinds = {(e.kind, e.loc.path) for e in m.entry_points}
    assert ("declared_script", "shop/cli.py") in kinds and ("main_guard", "shop/cli.py") in kinds
    assert ("package_script", "web/package.json") in kinds
    assert [(r.method, r.path, r.handler, r.loc.path) for r in m.routes] == [
        ("GET", "/total", "get_total", "shop/api.py")
    ]
    assert m.tests == {"tests/test_cart.py": ["test_total"]}
    assert [d["path"] for d in m.docs] == ["README.md"] and "pyproject.toml" in [
        c["path"] for c in m.config_files
    ]
    assert m.packages == ["shop"]
    s = project.summary(m)
    assert s["files"] == len(FILES) and s["routes"] == 1 and s["snapshot_digest"]


def test_dependency_graph_and_architecture() -> None:
    _, m = model()
    edges = {(e.source, e.target) for e in m.edges}
    assert ("shop/cart.py", "shop/pricing.py") in edges
    assert ("web/src/main.tsx", "web/src/App.tsx") in edges
    deps = {d.name: d.status for d in m.dependencies}
    assert deps["yaml" if "yaml" in deps else "pyyaml"] == "imported_not_declared"
    assert (
        deps["requests"] == "declared_not_imported" and deps["react-dom"] == "imported_not_declared"
    )
    assert "DEP001" in rules(m, "shop/pricing.py")
    comps = {c.id: c for c in m.components}
    assert comps["shop"].files >= 4
    assert "MD002" in rules(m, "README.md")  # broken relative link, the valid one is not flagged
    assert m.important_modules[0]["path"] == "shop/cart.py"
    assert project.dependents(m, ["shop/pricing.py"], 2) >= {"shop/cart.py", "shop/cli.py"}
    # a cycle is detected and reported
    cyc = {"p/__init__.py": "", "p/a.py": "from p import b\n", "p/b.py": "from p import a\n"}
    _, cm = model(cyc)
    assert cm.cycles and set(cm.cycles[0]) == {"p/a.py", "p/b.py"} and "IMP002" in rules(cm)
    # an unresolved internal import is reported, never invented
    _, um = model({"p/__init__.py": "", "p/a.py": "from p.missing import x\n"})
    assert "IMP001" in rules(um)


# ---- secrets ---------------------------------------------------------------------------------


def test_secrets_are_detected_without_exposing_values() -> None:
    _, m = model()
    sec = [i for i in m.issues if i.rule == "SEC001"]
    assert sec and sec[0].loc.path == "shop/config.yaml" and sec[0].loc.line == 2
    dumped = m.model_dump_json()
    assert SECRET not in dumped
    assert SECRET not in clean(f"password = '{SECRET}'")
    assert "os.environ" in clean("password = os.environ['PW']")  # references stay readable
    assert not scan("x.py", "token = get_token()\n")
    found = scan("t/test_x.py", f"api_key = 'abcd{SECRET}'\n", test=True)
    assert found and found[0].severity == "info" and SECRET not in found[0].model_dump_json()


# ---- quality, refactoring, change planning ------------------------------------------------------


def test_analysis_metrics_refactoring_and_plan() -> None:
    long_fn = (
        "def big(a, b, c, d, e, f, g, h):\n"
        + "".join(f"    if a == {i}:\n        b += {i}\n" for i in range(50))
        + "    return b\n"
    )
    files = {**FILES, "shop/big.py": long_fn}
    snap, m = model(files)
    rec = analysis.analyze(m, snap, ["shop"])
    assert rec["scope"] == ["shop"] and all(
        i["loc"]["path"].startswith("shop") for i in rec["issues"]
    )
    found = {r["rule"] for r in rec["refactoring"]}
    assert {"RF001", "RF002", "RF003"} <= found
    assert rec["statement"] == NOT_EXECUTED
    plan = analysis.plan_change(m, snap, "add a discount parameter to total", ["shop/cart.py"])
    assert plan["executed"] is False and len(plan["steps"]) == 7
    assert "tests/test_cart.py" in json.dumps(plan)


# ---- diagnosis -----------------------------------------------------------------------------------


def test_traceback_interpretation_and_confirmed_fix() -> None:
    snap, m = model()
    rep = diagnose.parse_report(TRACE, "")
    assert rep.kind == "python_traceback" and rep.error_type == "NameError"
    rec = diagnose.diagnose(m, snap, error_text=TRACE, description="", diagnosis_id="D1")
    frames = rec["report"]["frames"]
    assert [f["path"] for f in frames] == ["tests/test_cart.py", "shop/cart.py"]
    assert all(f["status"] == "mapped" for f in frames)
    h1 = rec["hypotheses"][0]
    assert h1["status"] == "confirmed_static" and "itemz" in h1["statement"]
    assert h1["proposed_fix"]["edits"][0]["new_text"].strip() == "return len(items)"
    assert rec["reproduced"] is False and len(rec["stages"]) == 9
    assert any("tests/test_cart.py" in t for t in rec["verification_tests"])


def test_root_cause_ranking_and_suspected_defects() -> None:
    snap, m = model()
    arity = diagnose.diagnose(m, snap, error_text=ARITY, description="", diagnosis_id="D2")
    top = arity["hypotheses"][0]
    assert top["status"] == "confirmed_static" and top["category"] == "signature_mismatch"
    assert "price_of" in top["statement"] and top["locations"][0]["path"] in (
        "shop/cart.py",
        "shop/pricing.py",
    )
    scores = [h["score"] for h in arity["hypotheses"]]
    assert scores == sorted(scores, reverse=True)  # ranked by evidence
    none = diagnose.diagnose(m, snap, error_text=NONE_ATTR, description="", diagnosis_id="D3")
    h = none["hypotheses"][0]
    assert h["status"] == "suspected" and "find" in h["statement"]
    # a frame that does not match the source is reported, not invented
    wrong = TRACE.replace("line 21", "line 3")
    w = diagnose.diagnose(m, snap, error_text=wrong, description="", diagnosis_id="D4")
    assert not [
        x for x in w["hypotheses"] if x["status"] == "confirmed_static" and x.get("proposed_fix")
    ]
    unknown = TRACE.replace("shop/cart.py", "lib/other.py")
    u = diagnose.diagnose(m, snap, error_text=unknown, description="", diagnosis_id="D5")
    assert u["report"]["frames"][-1]["status"] in ("unmapped", "external")
    desc = diagnose.diagnose(
        m, snap, error_text="", description="the total in cart is wrong", diagnosis_id="D6"
    )
    assert desc["hypotheses"] and all(x["status"] != "confirmed_static" for x in desc["hypotheses"])


def test_other_report_formats() -> None:
    snap, m = model()

    def run(text: str) -> dict[str, Any]:
        return diagnose.diagnose(m, snap, error_text=text, description="", diagnosis_id="X")

    js = run(
        "TypeError: Cannot read properties of undefined (reading 'x')\n"
        "    at App (/srv/web/src/App.tsx:2:10)\n    at render (node:internal/x:1:1)\n"
    )
    assert js["report"]["kind"] == "javascript_stack"
    assert js["report"]["frames"][0]["path"] == "web/src/App.tsx"
    assert all(h["status"] != "confirmed_static" for h in js["hypotheses"])
    tsc = run("web/src/broken.ts(2,16): error TS1005: ',' expected.\n")
    assert (
        tsc["report"]["kind"] == "typescript_compiler" and tsc["report"]["error_type"] == "TS1005"
    )
    assert tsc["hypotheses"][0]["category"] == "tool_reported"
    mypy = run('shop/cart.py:21: error: Name "itemz" is not defined  [name-defined]\n')
    assert mypy["report"]["kind"] == "mypy" and mypy["confirmed"]
    ruff = run("shop/pricing.py:1:8: F401 [*] `os` imported but unused\n")
    assert ruff["report"]["kind"] == "ruff"
    assert not [h for h in ruff["hypotheses"] if h["category"] == "runtime_error"]  # not raised
    # a pytest summary names the test, not the failing line: the location comes from the source
    py = run("FAILED tests/test_cart.py::test_total - NameError: name 'itemz' is not defined\n")
    assert py["report"]["kind"] == "pytest" and py["report"]["frames"] == []
    h = py["hypotheses"][0]
    assert h["status"] == "confirmed_static" and h["locations"][0]["path"] == "shop/cart.py"
    imp = run(
        "Traceback (most recent call last):\n"
        '  File "/srv/shop/pricing.py", line 2, in <module>\n    import yaml\n'
        "ModuleNotFoundError: No module named 'yaml'\n"
    )
    assert imp["hypotheses"][0]["category"] == "undeclared_dependency"
    attr = run(
        "Traceback (most recent call last):\n"
        '  File "/srv/shop/cli.py", line 1, in <module>\n    from shop.cart import total\n'
        "AttributeError: module 'shop.cart' has no attribute 'totl'\n"
    )
    a = attr["hypotheses"][0]
    assert a["status"] == "confirmed_static" and "total" in a["proposed_fix"]["description"]
    assert a["proposed_fix"]["edits"] is None  # 'totl' is not on that line: no edit invented
    vit = run(
        " FAIL  web/src/App.test.tsx > App\nAssertionError: expected 1 to be 2\n ❯ web/src/App.tsx:3:10\n"
    )
    assert vit["report"]["kind"] == "vitest" and vit["report"]["error_type"] == "AssertionError"
    plain = run("KeyError: 'apple'")
    assert plain["report"]["kind"] == "message" and plain["hypotheses"] == []
    assert all(x["reproduced"] is False for x in (js, tsc, mypy, ruff, py, imp, attr, vit, plain))


# ---- patches -------------------------------------------------------------------------------------


def _req(**kw: Any) -> patch.PatchRequest:
    base: dict[str, Any] = {
        "issue": "count() uses an undefined name",
        "edits": [
            {
                "path": "shop/cart.py",
                "kind": "replace",
                "old_text": "return len(itemz)",
                "new_text": "return len(items)",
                "reason": "itemz is undefined",
            }
        ],
        "expected_behavior": "count returns the number of items",
    }
    base.update(kw)
    return patch.PatchRequest.model_validate(base)


def test_patch_generation_is_traceable() -> None:
    snap, m = model()
    rec = patch.build(_req(), m, snap.files, root=".", patch_id="P1")
    assert rec["status"] == "proposed" and rec["applied"] is False
    [t] = rec["target_files"]
    assert t["original_sha256"] == snap.files["shop/cart.py"].sha256 and t["new_sha256"]
    [c] = rec["changes"]
    assert c["reason"] == "itemz is undefined" and c["line"] == 21
    assert "-    return len(itemz)" in rec["diff"] and "+    return len(items)" in rec["diff"]
    assert rec["issue"] and rec["expected_behavior"] and rec["verification_plan"]
    assert any("import the changed code" in r for r in rec["potential_regressions"])
    assert "tests/test_cart.py" in rec["affected_tests"]
    assert "PY112" in json.dumps(rec["validation"])  # the static delta shows the finding removed
    # invalid edits are refused, never guessed
    for bad, code in (
        ({"old_text": "nope"}, "anchor_not_found"),
        ({"path": "../x.py"}, None),
    ):
        edit = {**_req().edits[0].model_dump(), **bad}
        with pytest.raises((patch.PatchError, ValueError)) as exc:
            patch.build(_req(edits=[edit]), m, snap.files, root=".", patch_id="P")
        if code:
            assert getattr(exc.value, "code", "") == code
    secret = {**_req().edits[0].model_dump(), "new_text": f"password = '{SECRET}'"}
    with pytest.raises(patch.PatchError) as sec:
        patch.build(_req(edits=[secret]), m, snap.files, root=".", patch_id="P")
    assert sec.value.code == "secret_in_content"
    breaking = {**_req().edits[0].model_dump(), "new_text": "return len(items"}
    broken = patch.build(_req(edits=[breaking]), m, snap.files, root=".", patch_id="P2")
    assert broken["status"] == "invalid" and not broken["validation"]["syntax_ok"]


def test_patch_hash_validation_and_concurrent_modification() -> None:
    snap, m = model()
    rec = patch.build(_req(), m, snap.files, root=".", patch_id="P1")
    ok = patch.validate(rec, m, {"shop/cart.py": snap.files["shop/cart.py"]})
    assert ok["status"] == "valid" and ok["consistent"] and ok["syntax_ok"]
    changed = FILES["shop/cart.py"] + "\n# user edit\n"
    b = changed.encode()
    cur = SourceFile("shop/cart.py", hashlib.sha256(b).hexdigest(), len(b), changed)
    stale = patch.validate(rec, m, {"shop/cart.py": cur})
    assert stale["status"] == "stale" and stale["conflicts"][0]["path"] == "shop/cart.py"
    gone = patch.validate(rec, m, {"shop/cart.py": None})
    assert gone["status"] == "stale"


# ---- verification --------------------------------------------------------------------------------


def test_verification_report_is_honest() -> None:
    snap, m = model()
    rec = prog_verify.verify(m, snap, scope=None, changed=None, patch_validation=None)
    checks = {c["check"]: c for c in rec["checks"]}
    assert set(checks) >= {
        "syntax",
        "static_analysis",
        "type_check",
        "lint",
        "test_discovery",
        "test_planning",
        "dependency_consistency",
    }
    assert checks["syntax"]["status"] == "failed"  # broken.ts
    for c in ("type_check", "lint", "test_planning"):
        assert checks[c]["status"] == "not_run" and checks[c]["limitation"]
    assert rec["status"] == "issues_found"
    tooling = json.dumps(rec["tooling"])
    assert "pytest" in tooling and "mypy" in tooling and "npm run test" in tooling
    assert rec["statement"] == NOT_EXECUTED
    clean_snap, cm = model({"a.py": "def f(x: int) -> int:\n    return x\n"})
    ok = prog_verify.verify(cm, clean_snap, scope=None, changed=None, patch_validation=None)
    assert ok["status"] in ("static_checks_passed", "incomplete")
    assert ok["status"] != "verified"
    for kind in ("analysis", "verification"):
        body = analysis.analyze(m, snap, None) if kind == "analysis" else rec
        assert NOT_EXECUTED in prog_report.markdown(kind, body)


def test_interpret_requests() -> None:
    [d] = interpret(TRACE)
    assert d.tool_id == "programming.diagnose" and "itemz" in d.arguments["error_text"]
    assert interpret("show me the architecture of the project")[0].tool_id == (
        "programming.inspect_project"
    )
    ar = interpret("يوجد خطأ في الكود عند حساب المجموع")
    assert ar and ar[0].language == "ar" and ar[0].tool_id == "programming.diagnose"
    assert interpret("what is the weather") == []


# ---- integration: tools, Guardian, workspace, persistence ---------------------------------------


def prog_env(tmp: Path, db: Database | None = None) -> Any:
    e = make_env(tmp, db=db)
    svc = ProgrammingService(e.db)
    e.svc.base = ToolContext(workspace=e.svc.base.workspace, programming=svc)
    write(e.ws / "shop_proj")
    return e, svc


def test_tools_go_through_guardian_and_persist(tmp_path: Path) -> None:
    e, svc = prog_env(tmp_path)
    defs = {t.definition.id: t.definition for t in e.registry.list()}
    assert set(TOOL_IDS) <= set(defs)
    for tid in TOOL_IDS:
        d = defs[tid]
        assert d.category == "programming" and d.input_schema["additionalProperties"] is False
        assert "programming.analysis" in d.required_capabilities
    assert defs["programming.apply_patch"].required_capabilities[-1] == "fs.write"
    assert all(defs[t].risk == 0 for t in TOOL_IDS if t != "programming.apply_patch")
    bad = e.run("programming.inspect_project", {"path": "shop_proj", "run": "rm -rf /"})
    assert bad.status == "refused" and bad.error["code"] == "invalid_arguments"
    rec = e.run("programming.inspect_project", {"path": "shop_proj"})
    assert rec.status == "completed", rec.error
    out = rec.result["output"]
    assert out["summary"]["files"] == len(FILES) and out["statement"] == NOT_EXECUTED
    assert SECRET not in json.dumps(rec.result)
    row = svc.require(out["record_id"], "project")
    assert row.execution_id == rec.id and row.actor == "agent:research"
    assert SECRET not in json.dumps(row.record)
    d = e.svc.deliverable(rec.id)
    assert d["programming"]["executed"] is False and d["trust"] == "untrusted"
    actions = [r.action for r in e.guardian.audit.recent(50)]
    assert "execute:programming.inspect_project" in actions
    e.registry.set_enabled("programming.diagnose", False, actor="user:owner")
    off = e.run("programming.diagnose", {"path": "shop_proj", "error_text": TRACE})
    assert off.status == "refused" and off.error["code"] == "tool_disabled"
    assert e.guardian.audit.verify().ok
    e.db.close()
    db = Database.open(tmp_path / "tools.db")  # after a restart
    again = ProgrammingService(db)
    assert again.get(out["record_id"]) is not None and again.list(kind="project")
    db.close()


def test_workspace_boundary_and_sensitive_files(tmp_path: Path) -> None:
    e, _svc = prog_env(tmp_path)
    proj = e.ws / "shop_proj"
    (proj / ".env").write_text(f"API_KEY={SECRET}\n")
    (proj / "id.key").write_text(SECRET)
    (proj / "node_modules" / "x").mkdir(parents=True)
    (proj / "node_modules" / "x" / "index.js").write_text("x")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "leak.py").write_text(f"SECRET = '{SECRET}'\n")
    os.symlink(outside, proj / "linked")
    os.symlink(outside / "leak.py", proj / "leak.py")
    ws = e.svc.base.workspace
    snap = read_snapshot(ws, "shop_proj")
    reasons = {s["path"]: s["reason"] for s in snap.skipped}
    assert reasons[".env"] == "sensitive" and reasons["id.key"] == "sensitive"
    assert reasons["node_modules"] == "excluded_directory"
    assert reasons["linked"] == "symlink" and reasons["leak.py"] == "symlink"
    assert not any(
        SECRET in (f.text or "") for f in snap.files.values() if f.path != "shop/config.yaml"
    )
    # an import of a module that exists but is never read (sensitive name) is not an error
    (proj / "shop" / "secrets.py").write_text(f"TOKEN = '{SECRET}'\n")
    (proj / "shop" / "auth.py").write_text(
        "from shop.secrets import TOKEN\nfrom shop.missing import nope\n"
    )
    snap2 = read_snapshot(ws, "shop_proj")
    assert "shop/secrets.py" not in snap2.files
    m2 = project.build(snap2)
    imps = {i.module + ":" + ",".join(i.names): i for i in finfo(m2, "shop/auth.py").imports}
    assert imps["shop.secrets:TOKEN"].resolved == "shop/secrets.py"
    unresolved = [i for i in m2.issues if i.rule == "IMP001" and i.loc.path == "shop/auth.py"]
    assert [i.loc.line for i in unresolved] == [2]  # the missing one is still reported
    assert SECRET not in m2.model_dump_json()
    for path in ("..", "../outside", "/etc", "shop_proj/../../outside"):
        r = e.run("programming.inspect_project", {"path": path})
        assert r.status in ("refused", "failed"), (path, r.status)
    denied = e.run("programming.inspect_project", {"path": "private-data"})
    assert denied.status in ("refused", "failed")
    nodir = e.run("programming.inspect_project", {"path": "shop_proj/README.md"})
    assert nodir.status == "failed" and nodir.error["code"] == "not_a_directory"
    e.db.close()


def test_diagnose_propose_validate_and_apply(tmp_path: Path) -> None:
    e, svc = prog_env(tmp_path)
    proj = e.ws / "shop_proj"
    d = e.run("programming.diagnose", {"path": "shop_proj", "error_text": TRACE})
    assert d.status == "completed", d.error
    do = d.result["output"]
    assert do["status"] == "confirmed_static" and do["reproduced"] is False
    assert do["hypotheses"][0]["proposed_fix"]["mechanical"] is True
    p = e.run("programming.propose_patch", {"diagnosis_id": do["record_id"]})
    assert p.status == "completed", p.error
    po = p.result["output"]
    assert po["status"] == "proposed" and po["applied"] is False
    assert (proj / "shop/cart.py").read_text() == FILES["shop/cart.py"]  # nothing written
    assert svc.require(po["patch_id"]).parent_id == do["record_id"]
    v = e.run("programming.validate_patch", {"patch_id": po["patch_id"]})
    assert v.result["output"]["status"] == "valid"
    # agents can never apply; the user must confirm
    agent = e.run("programming.apply_patch", {"patch_id": po["patch_id"], "confirm": True})
    assert (
        agent.status in ("failed", "refused")
        and (proj / "shop/cart.py").read_text() == FILES["shop/cart.py"]
    )
    noconfirm = e.run("programming.apply_patch", {"patch_id": po["patch_id"]}, actor="user:owner")
    assert noconfirm.status == "refused"
    # a concurrent change makes the patch stale; nothing is overwritten
    (proj / "shop/cart.py").write_text(FILES["shop/cart.py"] + "# mine\n")
    stale = e.run("programming.validate_patch", {"patch_id": po["patch_id"]})
    assert stale.result["output"]["status"] == "stale"
    refused = e.run(
        "programming.apply_patch", {"patch_id": po["patch_id"], "confirm": True}, actor="user:owner"
    )
    assert refused.status == "failed" and refused.error["code"] == "patch_stale"
    assert (proj / "shop/cart.py").read_text().endswith("# mine\n")
    assert svc.require(po["patch_id"]).status == "stale"
    # restore and apply as the user
    (proj / "shop/cart.py").write_text(FILES["shop/cart.py"])
    ok = e.run(
        "programming.apply_patch", {"patch_id": po["patch_id"], "confirm": True}, actor="user:owner"
    )
    assert ok.status == "completed", ok.error
    assert ok.result["output"]["verification_status"] == "unverified"
    assert "return len(items)" in (proj / "shop/cart.py").read_text()
    row = svc.require(po["patch_id"])
    assert row.status == "applied" and row.record["verification_status"] == "unverified"
    twice = e.run(
        "programming.apply_patch", {"patch_id": po["patch_id"], "confirm": True}, actor="user:owner"
    )
    assert twice.status == "failed" and twice.error["code"] == "already_applied"
    actions = [r.action for r in e.guardian.audit.recent(80)]
    assert "execute:programming.apply_patch" in actions
    # verification after the patch: syntax still fails only for broken.ts; nothing is "verified"
    ver = e.run("programming.verify", {"path": "shop_proj", "patch_id": po["patch_id"]})
    assert ver.status == "completed", ver.error
    checks = {c["check"]: c["status"] for c in ver.result["output"]["checks"]}
    assert checks["type_check"] == "not_run" and checks["patch_consistency"] == "passed"
    intact = e.run("programming.validate_patch", {"patch_id": po["patch_id"]})
    assert intact.result["output"]["status"] == "applied_intact"
    (proj / "shop/cart.py").write_text("# rewritten\n")
    moved = e.run("programming.validate_patch", {"patch_id": po["patch_id"]})
    assert moved.result["output"]["status"] == "changed_since_apply"
    assert svc.require(po["patch_id"]).status == "applied"  # the history is not rewritten
    no_fix = e.run(
        "programming.propose_patch", {"diagnosis_id": do["record_id"], "hypothesis_id": "H2"}
    )
    assert no_fix.status == "failed" and no_fix.error["code"] == "no_mechanical_fix"
    e.db.close()


def test_explicit_patch_edits_and_errors(tmp_path: Path) -> None:
    e, _svc = prog_env(tmp_path)
    args = {
        "path": "shop_proj",
        "issue": "pricing default",
        "expected_behavior": "price_of works without a discount",
        "edits": [
            {
                "path": "shop/pricing.py",
                "kind": "replace",
                "old_text": "def price_of(item, discount):",
                "new_text": "def price_of(item, discount, currency):",
                "reason": "prices need a currency",
            }
        ],
    }
    p = e.run("programming.propose_patch", args)
    assert p.status == "completed", p.error
    assert any("signature" in r for r in p.result["output"]["potential_regressions"])
    missing = e.run("programming.propose_patch", {**args, "expected_behavior": None})
    assert missing.status == "failed" and missing.error["code"] == "invalid_arguments"
    anchor = e.run(
        "programming.propose_patch",
        {**args, "edits": [{**args["edits"][0], "old_text": "def nope():"}]},
    )
    assert anchor.status == "failed" and anchor.error["code"] == "anchor_not_found"
    none = e.run("programming.propose_patch", {"path": "shop_proj"})
    assert none.status == "failed" and none.error["code"] == "invalid_arguments"
    e.db.close()


# ---- API ----------------------------------------------------------------------------------------


def test_programming_api(client: Any, auth: dict[str, str], ctx: Any) -> None:
    root = ctx.settings.resolved_workspace_roots[0]
    write(root / "shop_api")
    try:
        assert client.get("/api/v1/programming/capabilities").status_code == 401
        caps = client.get("/api/v1/programming/capabilities", headers=auth).json()
        assert caps["static_tools_execute_code"] is False and caps["execution_requires_approval"]
        pre = client.post("/api/v1/programming/interpret", json={"text": TRACE}, headers=auth)
        assert pre.json()["proposals"][0]["tool_id"] == "programming.diagnose"
        made = client.post("/api/v1/programming/projects", json={"path": "shop_api"}, headers=auth)
        assert made.status_code == 201, made.text
        out = made.json()
        assert out["execution"]["status"] == "completed", out
        rid = out["output"]["record_id"]
        got = client.get(f"/api/v1/programming/records/{rid}", headers=auth).json()
        assert got["kind"] == "project" and SECRET not in json.dumps(got)
        md = client.get(f"/api/v1/programming/records/{rid}/report", headers=auth)
        assert md.headers["content-type"].startswith("text/markdown") and NOT_EXECUTED in md.text
        diag = client.post(
            "/api/v1/programming/diagnoses",
            json={"path": "shop_api", "error_text": TRACE},
            headers=auth,
        ).json()
        did = diag["output"]["record_id"]
        pat = client.post(
            "/api/v1/programming/patches", json={"diagnosis_id": did}, headers=auth
        ).json()
        pid = pat["output"]["patch_id"]
        val = client.post(f"/api/v1/programming/patches/{pid}/validate", headers=auth).json()
        assert val["output"]["status"] == "valid"
        assert (
            client.post(
                f"/api/v1/programming/patches/{pid}/apply", json={}, headers=auth
            ).status_code
            == 422
        )
        ver = client.post(
            "/api/v1/programming/verifications", json={"path": "shop_api"}, headers=auth
        ).json()
        assert ver["output"]["status"] == "issues_found"
        listed = client.get(
            "/api/v1/programming/records", params={"kind": "patch"}, headers=auth
        ).json()
        assert [i["record_id"] for i in listed["items"]] == [pid]
        assert client.get("/api/v1/programming/records/nope", headers=auth).status_code == 404
        assert (
            client.post("/api/v1/programming/projects", json={"path": "shop_api"}).status_code
            == 401
        )
        outside = client.post("/api/v1/programming/projects", json={"path": "../"}, headers=auth)
        assert outside.json()["execution"]["status"] in ("refused", "failed")
        applied = client.post(
            f"/api/v1/programming/patches/{pid}/apply", json={"confirm": True}, headers=auth
        ).json()
        assert applied["execution"]["status"] == "completed", applied
        assert "return len(items)" in (root / "shop_api/shop/cart.py").read_text()
        add_project(ctx.db, "P1")
        mem = client.post(
            f"/api/v1/programming/records/{did}/memory",
            json={
                "project_id": "P1",
                "notes": [
                    {"kind": "architecture_decision", "text": "Pricing stays in shop.pricing"}
                ],
            },
            headers=auth,
        )
        assert mem.status_code == 201, mem.text
        body = mem.json()
        assert body["created"] and not body["notes"][0]["superseded"]
        refs = client.get(
            f"/api/v1/programming/records/{did}/memory",
            params={"project_id": "P1"},
            headers=auth,
        ).json()["items"]
        assert {i["status"] for i in refs} >= {"active", "candidate"}
        actions = [r.action for r in ctx.guardian.audit.recent(80)]
        assert "programming.memory_reference" in actions
    finally:
        import shutil

        shutil.rmtree(root / "shop_api", ignore_errors=True)


# ---- agents, memory, research --------------------------------------------------------------------


def test_programming_agent_proposes_and_reports(tmp_path: Path) -> None:
    rig = make_rig(tmp_path / "core.db", tools=planning_tools())
    e, _svc = prog_env(tmp_path, db=rig.db)
    co = rig.core.coordinator
    co.tools = e.svc
    defn = rig.core.agents.get("programming").definition  # type: ignore[union-attr]
    assert "programming.diagnose" in defn.tools and "programming.apply_patch" not in defn.tools
    run = asyncio.run(co.run("Fix this bug in the python code:\n" + TRACE))
    view = co.get(run.id)
    agents = {a["agent_id"] for a in view["assignments"]}
    assert "programming" in agents and "verification" in agents
    proposed = {x["detail"]["tool_id"] for x in view["events"] if x["kind"] == "tool_proposed"}
    assert "programming.diagnose" in proposed
    assert not proposed & {"programming.apply_patch", "file.write"}
    computed = [
        f for r in view["results"] for f in r["body"]["findings"] if f["epistemic"] == "computed"
    ]
    assert computed and "not executed or reproduced" in computed[0]["statement"]
    ver = [r["body"] for r in view["results"] if r["agent_id"] == "verification"]
    assert any("static programming analysis" in f["statement"] for r in ver for f in r["findings"])
    recs = view["run"]["report"]["tools"]["programming_records"]
    assert recs and recs[0]["executed"] is False and recs[0]["reproduced"] is False
    rig.db.close()


def test_strategy_programming_with_support() -> None:
    from vector.agents.strategies import choose, edges

    s = choose(["research", "programming"])
    assert s == "programming_with_support"
    assert edges(s, ["research", "programming"]) == [("research", "programming")]
    assert choose(["programming"]) == "programming_then_verification"


def research_env(tmp: Path) -> Any:
    r = make(tmp, None)
    svc = ProgrammingService(r.db, memory=r.memory)
    r.tools.base = ToolContext(workspace=r.tools.base.workspace, programming=svc)
    write(tmp / "ws" / "shop_proj")
    add_project(r.db, "P1", "confidential")
    add_project(r.db, "P2")
    return r, svc


def test_memory_references_keep_status(tmp_path: Path) -> None:
    from vector.memory import MemoryQuery

    r, svc = research_env(tmp_path)
    rec = asyncio.run(
        r.tools.submit(
            "programming.diagnose", {"path": "shop_proj", "error_text": TRACE}, actor="user:owner"
        )
    )
    did = rec.result["output"]["record_id"]
    with pytest.raises(ToolError) as exc:
        svc.remember(did, project_id="P1", actor="agent:programming")
    assert exc.value.status == 403
    out = svc.remember(
        did,
        project_id="P1",
        actor="user:owner",
        notes=[{"kind": "design_preference", "text": "Prefer explicit loops in shop.cart"}],
    )
    items = {i["memory_id"]: i for i in svc.memory_references(did, project_id="P1")}
    [ref_id] = out["created"]
    ref = items[ref_id]
    assert ref["epistemic"] == "system_record"
    assert r.memory.get(ref_id).status == "active"  # the note did not supersede it
    assert ref["references"]["programming_record"] == did and ref["privacy"] == "confidential"
    assert "no code was executed" in ref["content"]
    cands = [items[c] for c in out["candidates"]]
    assert cands and all(
        c["status"] == "candidate" and c["epistemic"] == "inference" for c in cands
    )
    assert all("Unverified" in c["content"] for c in cands)  # diagnoses stay suggestions
    [note] = out["notes"]
    stored = r.memory.get(note["created"][0])
    assert stored is not None and stored.status == "active"
    assert stored.epistemic == "user_confirmed" and stored.subject.startswith(
        f"programming_note:{did}:"
    )
    assert svc.memory_references(did, project_id="P2") == []
    found = r.memory.search(MemoryQuery(text="programming diagnosis", project_id="P1", limit=20))
    assert ref_id in {f.id for f in found} and not set(out["candidates"]) & {f.id for f in found}
    again = svc.remember(did, project_id="P1", actor="user:owner")
    assert again["created"] == [] and again["candidates"] == []
    r.db.close()


def test_research_links_programming_records(tmp_path: Path) -> None:
    r, _svc = research_env(tmp_path)
    rid = r.create(QUESTION)["run"]["research_id"]
    rec = asyncio.run(
        r.tools.submit(
            "programming.inspect_project",
            {"path": "shop_proj", "research_id": rid},
            actor="user:owner",
        )
    )
    assert rec.status == "completed", rec.error
    pid = rec.result["output"]["record_id"]
    view = r.engine.get(rid)
    assert [p["record_id"] for p in view["programming_records"]] == [pid]
    rep = r.cont(rid)["report"]
    body = rep["body"]
    assert [p["record_id"] for p in body["programming"]] == [pid]
    for key in ("findings", "hypotheses", "evidence_comparison"):
        assert pid not in json.dumps(body.get(key, [])), key
    assert "## Programming analyses" in rep["markdown"]
    assert any("programming record" in x for x in body["limitations"])
    unknown = asyncio.run(
        r.tools.submit(
            "programming.inspect_project",
            {"path": "shop_proj", "research_id": "nope"},
            actor="user:owner",
        )
    )
    assert unknown.status == "failed" and unknown.error["code"] == "not_found"
    r.db.close()


def test_migration_down_removes_the_table(tmp_path: Path) -> None:
    import sqlite3

    from vector.persistence.migrator import Migrator

    assert "CREATE TABLE programming_record" in (MIGRATIONS / "0013_programming.up.sql").read_text()
    conn = sqlite3.connect(tmp_path / "m.db", isolation_level=None)
    m = Migrator(conn)
    m.migrate()

    def tables() -> set[str]:
        return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}

    assert "programming_record" in tables()
    m.migrate(12)
    assert "programming_record" not in tables() and "engineering_analysis" in tables()
    m.migrate()
    assert "programming_record" in tables()
    conn.close()


def test_base_install_and_no_execution(tmp_path: Path) -> None:
    """The engine imports no optional package and never runs the analysed code."""
    proj = tmp_path / "p"
    marker = tmp_path / "ran"
    write(proj, {"evil.py": f"open({str(marker)!r}, 'w').write('x')\nimport os\nos.system('x')\n"})
    script = textwrap.dedent(
        """
        import importlib.abc, sys
        class Block(importlib.abc.MetaPathFinder):
            def find_spec(self, name, path=None, target=None):
                if name.split(".")[0] in {"sympy", "mpmath", "numpy", "scipy", "pint"}:
                    raise ImportError("blocked: " + name)
        sys.meta_path.insert(0, Block())
        import vector.programming.project as project
        from vector.tools.programming import read_snapshot
        from vector.tools.workspace import Workspace
        from vector.programming import verify
        ws = Workspace(__import__("pathlib").Path(sys.argv[1]))
        snap = read_snapshot(ws, ".")
        m = project.build(snap)
        rec = verify.verify(m, snap, scope=None, changed=None, patch_validation=None)
        assert m.files[0].path == "evil.py", m.files
        print("ok", rec["status"])
        """
    )
    out = subprocess.run(  # noqa: S603
        [sys.executable, "-c", script, str(proj)],
        capture_output=True,
        text=True,
        timeout=120,
        cwd=tmp_path,
    )
    assert out.returncode == 0, out.stderr[-2000:]
    assert out.stdout.startswith("ok") and not marker.exists()
