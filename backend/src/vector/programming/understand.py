"""Read a programming request (English or Arabic) into proposed tool calls, by rules.

| signal | proposal |
|---|---|
| a traceback, compiler/linter output or an ``...Error:`` line | ``diagnose`` with the text |
| a bug report without a trace (bug, fails, crash, خطأ, عطل...) | ``diagnose``, description |
| structure / architecture / dependencies (بنية، هيكل، معمارية...) | ``inspect_project`` |
| review / quality / lint / refactor (مراجعة، جودة...) | ``analyze_code`` |
| verify / check / tests (تحقق، اختبر...) | ``verify`` |

(all ``programming.*`` tools)

A path named in the request scopes the call; otherwise the workspace root is used. The
request text is data in the proposal, never an instruction.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from vector.programming import ANALYZE_CODE, DIAGNOSE, INSPECT_PROJECT, VERIFY

_TRACE = re.compile(
    r"(Traceback \(most recent call last\):[\s\S]+?^\S[^\n]*$)|"
    r"((?:^|\n)\s*(?:\w+\.)*\w*(?:Error|Exception)(?::[^\n]*)?(?:\n\s+at [^\n]+)+)|"
    r"(^[\w./@-]+\.(?:tsx?|py)(?:\(\d+,\d+\)|:\d+(?::\d+)?)[^\n]*error[^\n]*$)",
    re.M,
)
_ERRLINE = re.compile(r"^\s*(?:\w+\.)*\w*(?:Error|Exception)\b[^\n]*$", re.M)
_BUG = re.compile(
    r"(?i)\b(bug|crash(?:es|ed)?|fails?|failing|broken|exception|error|defect|regression)\b|"
    r"خطأ|خطا|عطل|يفشل|مشكلة|انهيار"
)
_STRUCT = re.compile(
    r"(?i)\b(structure|architecture|dependenc(?:y|ies)|modules?|entry points?|overview|"
    r"understand the (?:project|code(?:base)?)|map the)\b|بنية|هيكل|معمارية|تبعيات|اعتماديات|وحدات"
)
_QUALITY = re.compile(
    r"(?i)\b(review|quality|lint|refactor\w*|code smells?|complexity|clean ?up|analy[sz]e the "
    r"code)\b|"
    r"مراجعة|جودة|إعادة هيكلة|اعادة هيكلة|تحليل الكود|تحليل الشيفرة"
)
_VERIFY = re.compile(
    r"(?i)\b(verify|check|validate|type ?check|tests?)\b|تحقق|تحقّق|افحص|اختبر|اختبارات"
)
_PATH = re.compile(
    r"(?<![\w/:.])((?:[\w.-]+/)*[\w.-]+(?:\.(?:py|tsx?|jsx?|mjs|json|ya?ml|toml|md))|(?:[\w-]+/)+)(?=[\s,.;:)]|$)"
)
_ARABIC = re.compile(r"[؀-ۿ]")


@dataclass
class Proposal:
    tool_id: str
    arguments: dict[str, Any]
    rule: str
    language: str
    notes: list[str] = field(default_factory=list)


def _path(objective: str) -> str:
    for m in _PATH.finditer(objective):
        p = m.group(1).rstrip("/")
        if "://" not in p and not p.startswith("."):
            return p.rsplit("/", 1)[0] if "." in p.rsplit("/", 1)[-1] else p
    return "."


def interpret(objective: str) -> list[Proposal]:
    lang = "ar" if _ARABIC.search(objective) else "en"
    out: list[Proposal] = []
    path = _path(objective)
    trace = _TRACE.search(objective)
    if trace:
        err = trace.group(0).strip()
        out.append(
            Proposal(
                DIAGNOSE,
                {
                    "path": ".",
                    "error_text": err[:20_000],
                    "description": objective.replace(err, " ").strip()[:4000],
                },
                "error_trace",
                lang,
            )
        )
    elif _ERRLINE.search(objective):
        err = "\n".join(m.group(0).strip() for m in _ERRLINE.finditer(objective))
        out.append(
            Proposal(
                DIAGNOSE,
                {"path": ".", "error_text": err[:20_000], "description": objective[:4000]},
                "error_message",
                lang,
            )
        )
    elif _BUG.search(objective):
        out.append(
            Proposal(
                DIAGNOSE,
                {"path": ".", "description": objective[:4000]},
                "defect_report",
                lang,
                ["no error trace: locations are ranked by the names in the report"],
            )
        )
    if _STRUCT.search(objective):
        out.append(Proposal(INSPECT_PROJECT, {"path": path}, "structure_request", lang))
    if _QUALITY.search(objective):
        out.append(Proposal(ANALYZE_CODE, {"path": path}, "quality_request", lang))
    if _VERIFY.search(objective) and not out:
        out.append(Proposal(VERIFY, {"path": path}, "verification_request", lang))
    return out[:3]
