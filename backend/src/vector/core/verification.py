"""Verification Engine v0: execution-integrity checks, not correctness checks.

Each check reports what was actually observed. Passing these checks means the request was
executed, delivered and recorded properly; it says nothing about whether the answer is true.
Scientific and mathematical verification belong to later, specialised engines.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from vector.core.understanding import Understanding
from vector.providers.types import GenerationResult

CheckStatus = Literal["passed", "warning", "failed", "not_applicable"]
NOTE = (
    "Integrity checks only (delivery, encoding, constraints, records). They do not verify that "
    "the content is correct."
)
_AR = re.compile(r"[؀-ۿ]")
_LAT = re.compile(r"[A-Za-z]")


class Check(BaseModel):
    model_config = ConfigDict(frozen=True)
    name: str
    status: CheckStatus
    detail: str


class Verification(BaseModel):
    status: Literal["passed", "passed_with_warnings", "failed"]
    checks: list[Check]
    note: str = NOTE

    def add(self, check: Check) -> None:
        self.checks.append(check)
        self.status = summarize(self.checks)

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


def summarize(checks: list[Check]) -> Literal["passed", "passed_with_warnings", "failed"]:
    if any(c.status == "failed" for c in checks):
        return "failed"
    if any(c.status == "warning" for c in checks):
        return "passed_with_warnings"
    return "passed"


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def verify_output(
    result: GenerationResult | None, streamed_text: str, u: Understanding
) -> list[Check]:
    checks: list[Check] = []
    if result is None:
        return [Check(name="response_received", status="failed", detail="no final result")]
    text = streamed_text
    checks.append(
        Check(
            name="response_received",
            status="passed" if text.strip() else "failed",
            detail=f"{len(text)} characters from {result.provider}/{result.model}"
            if text.strip()
            else "the provider returned no text",
        )
    )
    if result.stop_reason in ("end_turn", "stop_sequence"):
        checks.append(Check(name="stream_completed", status="passed", detail=result.stop_reason))
    elif result.stop_reason == "max_tokens":
        checks.append(
            Check(
                name="stream_completed",
                status="warning",
                detail="the answer stopped at the output-token limit and may be cut off",
            )
        )
    else:
        checks.append(
            Check(
                name="stream_completed",
                status="warning",
                detail=f"stop reason {result.stop_reason!r} ({result.raw_stop_reason or '-'})",
            )
        )
    if result.text and result.text != text:
        checks.append(
            Check(
                name="stream_consistency",
                status="warning",
                detail="streamed text differs from the provider's final text",
            )
        )
    try:
        text.encode("utf-8", errors="strict")
        bad = "�" in text
        checks.append(
            Check(
                name="valid_utf8",
                status="warning" if bad else "passed",
                detail="contains U+FFFD replacement characters" if bad else "encodes as UTF-8",
            )
        )
    except UnicodeEncodeError as exc:
        checks.append(Check(name="valid_utf8", status="failed", detail=str(exc)[:200]))
    checks.extend(_constraints(text, u))
    checks.append(
        Check(
            name="proposed_actions_not_executed",
            status="passed",
            detail=(
                "model output contained "
                + ", ".join(result.ignored_blocks)
                + " block(s); reported only, nothing was executed"
            )
            if result.ignored_blocks
            else "no action blocks in the output; nothing was executed",
        )
    )
    return checks


def _constraints(text: str, u: Understanding) -> list[Check]:
    out: list[Check] = []
    c = u.constraints
    words = len(re.findall(r"\S+", text))
    if c.max_words:
        ok = words <= c.max_words
        out.append(
            Check(
                name="constraint_max_words",
                status="passed" if ok else "warning",
                detail=f"{words} words (limit {c.max_words})",
            )
        )
    if c.max_sentences:
        n = len(re.findall(r"[.!?؟]+(?:\s|$)", text)) or 1
        out.append(
            Check(
                name="constraint_max_sentences",
                status="passed" if n <= c.max_sentences else "warning",
                detail=f"~{n} sentences (limit {c.max_sentences})",
            )
        )
    if c.max_items:
        n = len(re.findall(r"^\s*(?:\d+[.)]|[-*•])\s+", text, re.M))
        out.append(
            Check(
                name="constraint_max_items",
                status="passed" if n <= c.max_items else "warning",
                detail=f"{n} list items (limit {c.max_items})",
            )
        )
    if u.output_format == "code":
        has = "```" in text
        out.append(
            Check(
                name="format_code",
                status="passed" if has else "warning",
                detail="contains a fenced code block" if has else "no fenced code block found",
            )
        )
    elif u.output_format == "json":
        import json

        body = text.strip().removeprefix("```json").removeprefix("```").removesuffix("```")
        try:
            json.loads(body)
            out.append(Check(name="format_json", status="passed", detail="parses as JSON"))
        except ValueError:
            out.append(Check(name="format_json", status="warning", detail="not valid JSON"))
    target = c.answer_language or (u.language if u.language in ("ar", "en") else None)
    if target and u.intent != "translation" and u.output_format not in ("code", "json"):
        ar, lat = len(_AR.findall(text)), len(_LAT.findall(text))
        total = ar + lat
        share = (ar if target == "ar" else lat) / total if total else 0.0
        out.append(
            Check(
                name="answer_language",
                status="passed" if total == 0 or share >= 0.5 else "warning",
                detail=f"{share:.0%} of letters in the expected script ({target})",
            )
        )
    return out
