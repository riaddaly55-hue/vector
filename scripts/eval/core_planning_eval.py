"""Live evaluation of the Core's model planning (Supervisor Directive #1).

Runs each mission through the real Core chat path (``CoreEngine.handle``) with the owner's
configuration (``backend/.env``: hosted planning model, free tier, scholarly providers), the
real tool service and Guardian. Nothing is mocked. For every mission it records: which path
handled it (rules or model plan), the plan, whether it was valid, what executed, the plan's own
verification, an **independent ground-truth check** written here from the known answer (the
planner never sees it), latency and the model used.

A mission counts as an end-to-end success only if the plan was valid, every step completed,
the Core's verification passed AND the ground-truth check passed.

Usage (from backend/):  uv run python ../scripts/eval/core_planning_eval.py OUT_DIR [ids...]
The API key is read by the settings loader from backend/.env and is never printed.
"""

from __future__ import annotations

import asyncio
import json
import math
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from vector.api.app import build_context
from vector.core.orchestrator import ChatCommand
from vector.core.toolplanner import PlanReport, ToolPlanner
from vector.kernel.config import load_settings


def leaves(v: Any) -> list[Any]:
    if isinstance(v, dict):
        return [x for k in v for x in leaves(v[k])]
    if isinstance(v, list):
        return [x for i in v for x in leaves(i)]
    return [v]


def num(x: Any) -> float | None:
    if isinstance(x, bool):
        return None
    if isinstance(x, int | float):
        return float(x) if math.isfinite(x) else None
    if isinstance(x, str):
        try:
            f = float(x)
        except ValueError:
            return None
        return f if math.isfinite(f) else None
    return None


def has_value(outputs: dict[str, Any], expected: float, rel: float = 0.01) -> bool:
    """Some numeric leaf in the tool outputs equals ``expected`` within ``rel`` (sign-free)."""
    for x in leaves(outputs):
        n = num(x)
        if n is not None and abs(abs(n) - abs(expected)) <= rel * abs(expected) + 1e-12:
            return True
    return False


def has_all(outputs: dict[str, Any], values: list[float], rel: float = 1e-6) -> bool:
    return all(has_value(outputs, v, rel) for v in values)


def papers(outputs: dict[str, Any], minimum: int = 3) -> bool:
    """At least ``minimum`` records with a title and a provider id or DOI, from the tool."""
    found = 0
    for out in outputs.values():
        for r in out.get("results", []) if isinstance(out, dict) else []:
            if isinstance(r, dict) and r.get("title") and (r.get("doi") or r.get("provider_id")):
                found += 1
    return found >= minimum


def corr(outputs: dict[str, Any], lo: float, hi: float) -> bool:
    for x in leaves(outputs):
        n = num(x)
        if n is not None and lo <= n <= hi and n != 1.0:
            return True
    return False


Mission = dict[str, Any]
TRUTH: dict[str, Callable[[dict[str, Any]], bool]] = {}

MISSIONS: list[Mission] = [
    {
        "id": "en-math",
        "lang": "en",
        "area": "math",
        "text": "Find all real roots of x^3 - 6x^2 + 11x - 6 = 0, then verify each root by "
        "substituting it back into the polynomial.",
        "truth": "roots 1, 2, 3",
        "check": lambda o: has_all(o, [1.0, 2.0, 3.0]),
    },
    {
        "id": "en-sim",
        "lang": "en",
        "area": "simulation",
        "text": "A steel cantilever beam 2 m long (E = 200 GPa, I = 8e-6 m^4, A = 0.005 m^2) "
        "carries a 10 kN downward point load at its free end. Simulate it to find the tip "
        "deflection, then verify it against the formula PL^3/(3EI).",
        "truth": "tip deflection 0.0166667 m (PL^3/3EI)",
        "check": lambda o: has_value(o, 10000 * 2**3 / (3 * 200e9 * 8e-6)),
    },
    {
        "id": "en-cad",
        "lang": "en",
        "area": "cad",
        "text": "Model a 120 x 80 x 6 mm mounting plate with 4 holes of 8 mm diameter on a "
        "60 mm pitch, then check that the part is valid and report its volume.",
        "truth": "volume 120*80*6 - 4*pi*4^2*6 = 56393.6 mm^3 (or 5.63936e-5 m^3)",
        "check": lambda o: (
            has_value(o, 120 * 80 * 6 - 4 * math.pi * 16 * 6, 0.01)
            or has_value(o, (120 * 80 * 6 - 4 * math.pi * 16 * 6) * 1e-9, 0.01)
        ),
    },
    {
        "id": "en-research",
        "lang": "en",
        "area": "research",
        "text": "Search the scholarly literature for papers on perovskite solar cell stability "
        "and list three of them with their titles and years.",
        "truth": ">= 3 real records with title and DOI/provider id",
        "check": lambda o: papers(o, 3),
    },
    {
        "id": "en-multi",
        "lang": "en",
        "area": "multi-step (simulation + scientific)",
        "text": "Simulate steady 1D heat conduction through a 0.2 m thick wall with thermal "
        "conductivity 1.5 W/(m K), 100 C on one face and 20 C on the other, then compute "
        "the heat flux with q = k*(T1 - T2)/L and check that the simulation agrees.",
        "truth": "heat flux 600 W/m^2",
        "check": lambda o: has_value(o, 1.5 * 80 / 0.2),
    },
    {
        "id": "ar-math",
        "lang": "ar",
        "area": "math",
        "text": "احسب التكامل المحدد للدالة x*e^x من 0 إلى 1، ثم تحقق من النتيجة عدديًا.",
        "truth": "integral = 1",
        "check": lambda o: has_value(o, 1.0, 1e-6),
    },
    {
        "id": "ar-dataset",
        "lang": "ar",
        "area": "dataset analysis",
        "text": "حلل هذه البيانات واذكر معامل الارتباط بين درجة الحرارة والمبيعات وتحقق منه:\n"
        "temp,sales\n20,200\n22,221\n25,262\n27,281\n30,309\n32,331\n35,358",
        "truth": "Pearson r ~ 0.999 (strong positive)",
        "check": lambda o: corr(o, 0.99, 0.99999),
    },
    {
        "id": "ar-sim",
        "lang": "ar",
        "area": "simulation",
        "text": "عارضة فولاذية بسيطة الارتكاز طولها 4 م (E = 210 GPa، I = 1e-5 m^4، "
        "A = 0.01 m^2) عليها حمل نقطي 20 kN للأسفل في منتصفها. احسب بالمحاكاة انحراف "
        "المنتصف ثم تحقق منه بالمعادلة PL^3/(48EI).",
        "truth": "mid-span deflection 0.0126984 m",
        "check": lambda o: has_value(o, 20000 * 4**3 / (48 * 210e9 * 1e-5)),
    },
    {
        "id": "ar-research",
        "lang": "ar",
        "area": "research",
        "text": "ابحث في الأدبيات العلمية عن أوراق حول تخزين الطاقة بالهيدروجين واذكر ثلاثة "
        "منها مع عناوينها وسنواتها.",
        "truth": ">= 3 real records with title and DOI/provider id",
        "check": lambda o: papers(o, 3),
    },
    {
        "id": "ar-multi",
        "lang": "ar",
        "area": "multi-step (CAD + scientific)",
        "text": "صمّم صفيحة 100×100×5 مم فيها أربعة ثقوب قطر كل منها 10 مم بتباعد 50 مم، "
        "ثم احسب كتلتها إذا كانت من الألومنيوم بكثافة 2700 kg/m^3.",
        "truth": "mass (50000 - 4*pi*25*5) mm^3 * 2700 kg/m^3 = 0.130759 kg",
        "check": lambda o: (
            has_value(o, (100 * 100 * 5 - 4 * math.pi * 25 * 5) * 1e-9 * 2700, 0.01)
            or has_value(o, (100 * 100 * 5 - 4 * math.pi * 25 * 5) * 1e-9 * 2700 * 1000, 0.01)
        ),
    },
]


# Held-out missions: written after the prompt changes of runs 1-3 and never used to tune
# anything; run with the ids "ho-..." to measure generalisation.
HELD_OUT: list[Mission] = [
    {
        "id": "ho-en-matrix",
        "lang": "en",
        "area": "math",
        "text": "Compute the determinant and the eigenvalues of the matrix [[4, 1], [2, 3]], "
        "then check that the product of the eigenvalues equals the determinant.",
        "truth": "det 10; eigenvalues 2 and 5",
        "check": lambda o: has_all(o, [10.0, 2.0, 5.0]),
    },
    {
        "id": "ho-en-ode",
        "lang": "en",
        "area": "simulation",
        "text": "Simulate exponential decay dy/dt = -0.5*y with y(0) = 10 from t = 0 to 4, then "
        "verify the final value against the exact solution 10*exp(-2).",
        "truth": "y(4) = 1.35335",
        "check": lambda o: has_value(o, 10 * math.exp(-2), 0.005),
    },
    {
        "id": "ho-ar-units",
        "lang": "ar",
        "area": "scientific (units)",
        "text": "حوّل 72 كم/ساعة إلى متر/ثانية، ثم تحقق من النتيجة بحساب 72*1000/3600.",
        "truth": "20 m/s",
        "check": lambda o: has_value(o, 20.0, 1e-6),
    },
    {
        "id": "ho-ar-stats",
        "lang": "ar",
        "area": "dataset analysis",
        "text": "احسب المتوسط والانحراف المعياري لهذه القياسات وتحقق من المتوسط: "
        "12.1, 11.8, 12.4, 12.0, 11.9, 12.2",
        "truth": "mean 12.0667",
        "check": lambda o: has_value(o, sum([12.1, 11.8, 12.4, 12.0, 11.9, 12.2]) / 6, 1e-4),
    },
]
MISSIONS = MISSIONS + HELD_OUT


class RecordingPlanner(ToolPlanner):
    """The production planner, keeping the last report (with outputs) for scoring."""

    last: PlanReport | None = None

    async def plan(self, mission: str, **kw: Any) -> PlanReport:  # type: ignore[override]
        report = await super().plan(mission, **kw)
        self.last = report
        return report


class Sink:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    async def __call__(self, e: dict[str, Any]) -> None:
        self.events.append(e)


async def main(out_dir: Path, only: list[str]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)  # noqa: ASYNC240 - one-off setup in a CLI script
    settings = load_settings().model_copy(update={"data_dir": out_dir / "data"})
    if not settings.core_model_planning:
        raise SystemExit("core_model_planning is off in backend/.env")
    ctx = build_context(settings)
    old = ctx.core.toolplanner
    rec = RecordingPlanner(
        ctx.router, ctx.core.engines, preferred_providers=settings.core_planning_providers
    )
    rec.allowlist, rec.timeout_s, rec.thinking = old.allowlist, old.timeout_s, old.thinking
    ctx.core.toolplanner = rec
    rows = []
    for i, m in enumerate(MISSIONS):
        if only and m["id"] not in only:
            continue
        if not only and m["id"].startswith("ho-"):
            continue  # held-out missions run only when asked for
        rec.last = None
        sink = Sink()
        t0 = time.monotonic()
        rid = f"eval-{m['id']}-{int(time.time())}"
        out = await ctx.core.handle(ChatCommand(request_id=rid, content=m["text"]), sink)
        wall = time.monotonic() - t0
        rep = rec.last
        path = "model_plan" if rep is not None and rep.status not in ("no_tools",) else "rules"
        if any(e["type"] == "engine.intent" for e in sink.events):
            path = "rules"
        outputs = rep.outputs if rep is not None else {}
        truth_ok = bool(outputs) and bool(m["check"](outputs))
        d = rep.to_dict() if rep is not None else {}
        row = {
            "id": m["id"],
            "lang": m["lang"],
            "area": m["area"],
            "path": path,
            "core_state": out.state.value,
            "plan_status": d.get("status"),
            "valid": d.get("valid"),
            "repair_rounds": max(0, len(d.get("rounds") or []) - 1),
            "executed": bool(rep)
            and all(s.status == "completed" for s in rep.steps)
            and bool(rep.steps),
            "steps": [(s["id"], s["tool_id"], s["status"]) for s in d.get("steps", [])],
            "engines": sorted({s["tool_id"].split(".")[0] for s in d.get("steps", [])}),
            "plan_verified": d.get("verified"),
            "truth": m["truth"],
            "truth_ok": truth_ok,
            "success": bool(
                rep and rep.valid and rep.verified and truth_ok and out.state.value == "completed"
            ),
            "model_calls": [
                (c["purpose"], c["provider"], c["model"], round(c["latency_s"], 2), c["ok"])
                for c in d.get("model_calls", [])
            ],
            "planned_by": d.get("planned_by"),
            "plan_latency_s": d.get("plan_latency_s"),
            "execute_latency_s": d.get("execute_latency_s"),
            "wall_s": round(wall, 2),
            "answer": out.text[:1200],
            "errors": d.get("validation_errors"),
        }
        rows.append(row)
        (out_dir / f"{m['id']}.json").write_text(
            json.dumps(
                {"row": row, "report": rep.to_dict(with_outputs=True) if rep else None,
                 "replies": rep.replies if rep else [],
                 "events": [e for e in sink.events if e["type"] != "chat.delta"][:80]},
                ensure_ascii=False, indent=1, default=str,
            )
        )  # fmt: skip
        mark = "PASS" if row["success"] else "FAIL"
        print(
            f"[{i + 1}/{len(MISSIONS)}] {mark} {m['id']:<12} path={path} plan={row['plan_status']}"
            f" valid={row['valid']} verified={row['plan_verified']} truth={truth_ok}"
            f" model={(row['planned_by'] or {}).get('model')} wall={row['wall_s']}s",
            flush=True,
        )
        await asyncio.sleep(2)  # stay well inside the free tier's per-minute limit
    (out_dir / "summary.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1))
    ok = sum(r["success"] for r in rows)
    print(f"END-TO-END SUCCESS {ok}/{len(rows)}")


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1]), sys.argv[2:]))
