"""Core ↔ engines: the Core picks an engine for a request and runs it through the tool service.

The Core reads the request with rules (no model, nothing in the message is executed) and, when
it recognises an engine operation, hands the tool id and structured arguments to the injected
:class:`EnginePort`. The API wires the port to the tool service, so Guardian decides and audits
every call exactly as if the user had invoked the tool; a call that needs approval waits for it.
The reply is the engine's own result and verification, never a model's paraphrase of it.

Recognisers are a list: each returns an :class:`EngineIntent` or None, and the first match wins.
New engines add a recogniser here (structured arguments only, validated by the tool's schema).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class EngineIntent:
    tool_id: str
    arguments: dict[str, Any]
    engine: str  # a short engine name for the user ("scientific computing")
    summary: dict[str, str]  # "en" / "ar": what will be done


@dataclass
class EngineResult:
    status: str  # the tool execution status: completed | awaiting_approval | refused | failed ...
    output: dict[str, Any] = field(default_factory=dict)
    execution_id: str | None = None
    error: dict[str, Any] = field(default_factory=dict)


class EnginePort(Protocol):
    def available(self, tool_id: str) -> bool: ...

    async def run(
        self,
        tool_id: str,
        arguments: dict[str, Any],
        *,
        actor: str,
        conversation_id: str,
        task_id: str,
    ) -> EngineResult: ...


# ---- recognisers --------------------------------------------------------------------------

# a maths expression: no letters runs longer than a function name, no prose
_MATH_CHARS = re.compile(r"^[0-9A-Za-z_+\-*/^().,= \t√πe]+$")
_FUNCS = {
    "sin", "cos", "tan", "exp", "log", "ln", "sqrt", "pi", "oo", "asin", "acos", "atan",
    "sinh", "cosh", "tanh", "abs",
}  # fmt: skip


def _math(text: str) -> str | None:
    """The expression if ``text`` is plainly a maths expression, else None."""
    t = text.strip().rstrip(".?!؟").strip()
    t = t.replace("^", "**").replace("√", "sqrt").replace("π", "pi").replace("−", "-")
    if not t or len(t) > 300 or not _MATH_CHARS.match(t):
        return None
    t = re.sub(r"(?<![A-Za-z_])(\d+(?:\.\d+)?)\s*([A-Za-z(])", r"\1*\2", t)  # 5x -> 5*x
    words = re.findall(r"[A-Za-z_]+", t)
    if any(len(w) > 1 and w.lower() not in _FUNCS for w in words):
        return None  # prose, not maths
    if not re.search(r"[0-9a-zA-Z]", t) or not re.search(r"[+\-*/=()]|\*\*", t):
        return None
    return t


_SOLVE = re.compile(
    r"^\s*(?:please\s+)?(?:solve|حل|حلّ)\s*:?\s*(?:for\s+([a-z])\s*:?\s*)?(.+)$", re.I
)
_DIFF = re.compile(
    r"^\s*(?:please\s+)?(?:differentiate|derive|(?:find\s+)?the\s+derivative\s+of|derivative\s+of|"
    r"اشتق|مشتقة)\s*:?\s*(.+?)(?:\s+(?:with\s+respect\s+to|wrt|بالنسبة\s+(?:إلى|ل))\s+([a-z]))?\s*$",
    re.I,
)
_INT = re.compile(
    r"^\s*(?:please\s+)?(?:integrate|(?:find\s+)?the\s+integral\s+of|integral\s+of|كامل|تكامل)"
    r"\s*:?\s*(.+?)(?:\s+(?:from|من)\s+(\S+)\s+(?:to|إلى|الى)\s+(\S+))?\s*$",
    re.I,
)
_SIMP = re.compile(
    r"^\s*(?:please\s+)?(simplify|expand|factor|factorise|factorize|بسّط|بسط|حلل|فك)\s*:?\s*(.+)$",
    re.I,
)
_MODES = {
    "simplify": "simplify", "بسّط": "simplify", "بسط": "simplify", "expand": "expand",
    "فك": "expand", "factor": "factor", "factorise": "factor", "factorize": "factor",
    "حلل": "factor",
}  # fmt: skip
_EVAL = re.compile(
    r"^\s*(?:please\s+)?(?:calculate|compute|evaluate|what\s+is|احسب)\s*:?\s*(.+)$", re.I
)


def _free(expr: str) -> list[str]:
    return [w for w in re.findall(r"[A-Za-z_]+", expr) if w.lower() not in _FUNCS and w != "e"]


def _variable(expr: str) -> str:
    names = _free(expr)
    return names[0] if names else "x"


_VERB = {"simplify": "Simplifying", "expand": "Expanding", "factor": "Factoring"}
_VERB_AR = {"simplify": "تبسيط", "expand": "فك", "factor": "تحليل"}


def _scientific(text: str) -> EngineIntent | None:
    eng = "scientific computing"
    m = _SOLVE.match(text)
    if m and (expr := _math(m.group(2))):
        args: dict[str, Any] = {"equations": [e.strip() for e in expr.split(",") if e.strip()]}
        if m.group(1):
            args["variables"] = [m.group(1)]
        return EngineIntent("math.solve", args, eng, {"en": f"Solving {expr}", "ar": f"حل {expr}"})
    m = _DIFF.match(text)
    if m and (expr := _math(m.group(1))):
        var = m.group(2) or _variable(expr)
        return EngineIntent(
            "math.differentiate",
            {"expression": expr, "variable": var},
            eng,
            {
                "en": f"Differentiating {expr} with respect to {var}",
                "ar": f"اشتقاق {expr} بالنسبة إلى {var}",
            },
        )
    m = _INT.match(text)
    if m and (expr := _math(m.group(1))):
        args = {"expression": expr, "variable": _variable(expr)}
        lo, hi = m.group(2), m.group(3)
        if lo and hi and _math(lo + "+0") and _math(hi + "+0"):
            args.update(lower=lo.replace("^", "**"), upper=hi.replace("^", "**"))
        return EngineIntent(
            "math.integrate", args, eng, {"en": f"Integrating {expr}", "ar": f"تكامل {expr}"}
        )
    m = _SIMP.match(text)
    if m and (expr := _math(m.group(2))):
        mode = _MODES.get(m.group(1).lower(), "simplify")
        return EngineIntent(
            "math.simplify",
            {"expression": expr, "mode": mode},
            eng,
            {"en": f"{_VERB[mode]} {expr}", "ar": f"{_VERB_AR[mode]} {expr}"},
        )
    m = _EVAL.match(text)
    if m and (expr := _math(m.group(1))) and "=" not in expr and not _free(expr):
        return EngineIntent(
            "math.simplify",
            {"expression": expr, "mode": "simplify"},
            eng,
            {"en": f"Evaluating {expr}", "ar": f"حساب {expr}"},
        )
    return None


_NUM = r"(\d+(?:\.\d+)?)"
_PLATE = re.compile(
    r"^\s*(?:please\s+)?(?:make|build|create|design|model|اصنع|ابن|ابنِ|أنشئ|صمم)\s+(?:a|an|لوحًا|لوحا|لوح)?\s*"
    r"(?:plate|لوحًا|لوحا|لوح)?\s*"
    + _NUM
    + r"\s*[x×]\s*"
    + _NUM
    + r"\s*[x×]\s*"
    + _NUM
    + r"\s*(mm|cm|m|مم)?(.*)$",
    re.I,
)
_HOLES = re.compile(r"(\d+)\s*(?:holes?|ثقوب|ثقبًا|ثقبا|ثقب)", re.I)
_DIAM = re.compile(r"(?:of|diameter|قطر|بقطر)\s*" + _NUM, re.I)
_PITCH = re.compile(
    r"(?:(?:pitch|spacing|تباعد|بتباعد|خطوة)\s*(?:of\s*)?"
    + _NUM
    + r"|"
    + _NUM
    + r"\s*(?:mm|cm|m|مم)?\s*(?:pitch|spacing|apart))",
    re.I,
)


def _plate(text: str) -> EngineIntent | None:
    """ "make a 120x80x8 mm plate with 4 holes of 10 mm at 25 mm pitch" → geometry.cad_plate
    (no export block, so nothing is written; the mesh is built and checked)."""
    m = _PLATE.match(text)
    if not m or not re.search(r"plate|لوح", text, re.I):
        return None
    length, width, thick = (float(m.group(i)) for i in (1, 2, 3))
    unit = {"مم": "mm", None: "mm"}.get(m.group(4), (m.group(4) or "mm").lower())
    req: dict[str, Any] = {"length": length, "width": width, "thickness": thick, "unit": unit}
    rest = m.group(5) or ""
    holes = _HOLES.search(rest)
    if holes:
        diam, pitch = _DIAM.search(rest), _PITCH.search(rest)
        if not diam:
            return None  # holes without a diameter: let the ordinary path ask
        req["hole_count"] = int(holes.group(1))
        req["hole_diameter"] = float(diam.group(1))
        if pitch:
            req["pitch"] = float(pitch.group(1) or pitch.group(2))
    dims = f"{length:g}×{width:g}×{thick:g} {unit}"
    return EngineIntent(
        "geometry.cad_plate",
        {"requirements": req},
        "CAD (mesh solids)",
        {"en": f"Building a {dims} plate", "ar": f"بناء لوح {dims}"},
    )


_DATASET = re.compile(
    r"^\s*(?:please\s+)?(?:analy[sz]e|find\s+patterns\s+in|explore|حلّل|حلل|استكشف)\s+"
    r"(?:the\s+)?(?:dataset|data|table|البيانات|الجدول|مجموعة\s+البيانات)?\s*:?\s*"
    r"([\w./-]+\.(?:csv|tsv|json))\s*$",
    re.I,
)


def _dataset(text: str) -> EngineIntent | None:
    """ "analyse dataset results/run.csv" → discovery.analyze_dataset (read-only; Guardian also
    checks fs.read on the file)."""
    m = _DATASET.match(text)
    if not m or ".." in m.group(1):
        return None
    path = m.group(1)
    return EngineIntent(
        "discovery.analyze_dataset",
        {"path": path},
        "pattern discovery",
        {"en": f"Analysing the dataset {path}", "ar": f"تحليل البيانات {path}"},
    )


RECOGNISERS: list[Callable[[str], EngineIntent | None]] = [_scientific, _plate, _dataset]


def read_intent(text: str) -> EngineIntent | None:
    """The engine operation this message asks for, or None (then the Core answers normally)."""
    for rec in RECOGNISERS:
        intent = rec(text)
        if intent is not None:
            return intent
    return None


def _exact(v: Any) -> str | None:
    if isinstance(v, dict) and "exact" in v:
        return str(v["exact"] if v["exact"] is not None else v.get("numeric"))
    return None


def format_result(result: Any) -> str:
    """The engine's computed values as plain text (exact forms; nothing is re-derived here)."""
    if not isinstance(result, dict):
        return "" if result is None else str(result)
    sols = result.get("solutions")
    if isinstance(sols, list):
        parts = []
        for sol in sols:
            if isinstance(sol, dict):
                parts.append(", ".join(f"{k} = {_exact(v) or v}" for k, v in sol.items()))
        return "; ".join(parts) if parts else "no solution"
    lines = []
    for key, val in result.items():
        if (txt := _exact(val)) is not None:
            lines.append(f"{key} = {txt}")
    return "\n".join(lines)


def reply(intent: EngineIntent, res: EngineResult, lang: str) -> str:
    """The user-facing text: what was done, the engine's own summary and its verification."""
    head = intent.summary.get(lang) or intent.summary["en"]
    out = res.output
    body = format_result(out.get("result")) or str(out.get("text") or "").strip()
    ver = out.get("verification") or {}
    status = ver.get("status") if isinstance(ver, dict) else None
    if status is None and isinstance(out.get("verdict"), str):
        status = str(out["verdict"])
    if status and isinstance(ver, dict) and ver.get("summary"):
        status = f"{status} ({ver['summary']})"
    if lang == "ar":
        tail = f"التحقق: {status}" if status else ""
        engine = f"(المحرك: {intent.engine}، الأداة {intent.tool_id})"
    else:
        tail = f"Verification: {status}" if status else ""
        engine = f"(engine: {intent.engine}, tool {intent.tool_id})"
    return "\n\n".join(x for x in (f"{head} {engine}", body, tail) if x)
