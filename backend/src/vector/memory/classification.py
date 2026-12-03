"""Memory classification: should a candidate be remembered, where, and for how long.

The classifier is a pipeline of small named checks (``CHECKS``) so it can be extended
without touching extraction. Each check may veto a candidate or adjust the decision and
must append a reason. Rules are conservative: uncertain or model-produced information is
kept as a *candidate* (not retrieved for context until the user confirms it), secrets are
never stored, and project knowledge without a project is not remembered at all.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from vector.memory.models import USER_EPISTEMIC, Candidate, Category, Classification
from vector.memory.secrets import secret_reasons
from vector.memory.text import terms

SHORT_TERM_TTL_HOURS = 24

LONG_TERM = frozenset(
    {"explicit_memory", "preference", "identity", "personal_fact", "long_term_objective"}
)
PROJECT = frozenset(
    {
        "decision",
        "specification",
        "constraint",
        "file",
        "dependency",
        "issue",
        "resolution",
        "completed_work",
        "pending_task",
        "milestone",
        "project_objective",
    }
)
SEMANTIC = frozenset({"definition", "relation"})
EPISODIC = frozenset({"task_outcome", "lesson", "event"})
SHORT_TERM = frozenset({"current_objective", "temporary"})


def category_of(kind: str) -> Category | None:
    for cat, kinds in (
        ("long_term", LONG_TERM),
        ("project", PROJECT),
        ("semantic", SEMANTIC),
        ("episodic", EPISODIC),
        ("short_term", SHORT_TERM),
    ):
        if kind in kinds:
            return cat  # type: ignore[return-value]
    return None


@dataclass
class Situation:
    project_id: str | None
    conversation_id: str | None


Check = Callable[[Candidate, Situation, Classification], None]


def _secrets(c: Candidate, s: Situation, d: Classification) -> None:
    why = secret_reasons(c.content) or secret_reasons(c.quote)
    if why:
        d.remember = False
        d.reasons.append("not stored: " + "; ".join(why))


def _category(c: Candidate, s: Situation, d: Classification) -> None:
    cat = category_of(c.kind)
    if cat is None:
        d.remember = False
        d.reasons.append(f"unknown kind {c.kind!r}")
        return
    d.category = cat
    d.reasons.append(f"kind {c.kind} -> {cat} memory")
    if cat == "project":
        if s.project_id is None:
            d.remember = False
            d.reasons.append("project knowledge outside a project is not remembered")
        d.project_scoped = True
    elif cat in ("episodic", "short_term") and s.project_id is not None:
        d.project_scoped = True
    elif cat == "long_term" and c.kind == "explicit_memory" and s.project_id is not None:
        # "remember that ..." inside a project stays with the project (no leakage).
        d.project_scoped = True
        d.reasons.append("explicit memory said inside a project stays scoped to it")


def _too_small(c: Candidate, s: Situation, d: Classification) -> None:
    if c.subject and c.value:
        return  # a keyed fact (name, language preference, spec) is meaningful on its own
    if len(terms(c.content)) < 2:
        d.remember = False
        d.reasons.append("too little content to be useful")


def _persistence(c: Candidate, s: Situation, d: Classification) -> None:
    if d.category == "short_term":
        d.persistence = "temporary"
        d.expiration = "ttl"
        d.ttl_hours = SHORT_TERM_TTL_HOURS
        if s.conversation_id is None:
            d.remember = False
            d.reasons.append("short-term context needs a conversation")
        d.reasons.append(f"temporary: expires after {SHORT_TERM_TTL_HOURS}h")
    elif c.kind == "pending_task":
        d.expiration = "until_superseded"


def _epistemic(c: Candidate, s: Situation, d: Classification) -> None:
    if c.epistemic == "user_confirmed":
        d.confidence = "high"
        d.reasons.append("explicitly confirmed by the user")
    elif c.epistemic == "user_stated":
        d.confidence = "medium"
        d.reasons.append("stated by the user")
    elif c.epistemic == "system_record":
        d.confidence = "high"
        d.reasons.append("record of what the system did")
    elif c.epistemic == "temporary_context":
        d.confidence = "medium"
    else:
        # model claims, inferences and hypotheses (including hedged user sentences) are
        # never turned into established memory automatically.
        d.status = "candidate"
        d.confidence = "low"
        d.reasons.append(
            f"{c.epistemic.replace('_', ' ')}: kept as a candidate until the user confirms it"
        )
    if c.epistemic not in USER_EPISTEMIC and d.category == "long_term":
        d.status = "candidate"
        d.reasons.append("long-term memory about the user requires the user's own statement")


CHECKS: list[Check] = [_secrets, _category, _too_small, _persistence, _epistemic]


def classify(c: Candidate, situation: Situation) -> Classification:
    d = Classification(remember=True)
    for check in CHECKS:
        check(c, situation, d)
        if not d.remember:
            break
    return d
