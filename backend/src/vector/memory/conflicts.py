"""Conflict detection and resolution policy.

Two memories conflict when they share a ``subject`` key (for example ``pref:answer_language``
or ``spec:database``) in the same scope but state different values.

Policy (never silently overwrite):
* the same value again -> not a conflict (treated as reinforcement);
* the current objective of a conversation -> the newer one supersedes (it is temporary
  context, not a fact);
* a mission outcome (system record, subject = the mission's canonical key) with a different
  status -> the newer run supersedes the older record: both are factual records of what the
  system did, the newer one is the current outcome, and the older one stays inspectable
  (``superseded``, with its sources and history);
* the user explicitly signals a change ("from now on", "changed to", "بدلًا من", "لم يعد")
  -> the older memory is marked ``superseded`` with a reference to the new one; its
  content, sources and version history are preserved;
* anything else -> both memories stay, an **unresolved** conflict is recorded and both are
  retrieved with a warning. The newest statement is not chosen automatically, because the
  older one may still be valid (e.g. a different component or context).

Only the user resolves an unresolved conflict (``keep_both``, ``prefer_a``, ``prefer_b``).
"""

from __future__ import annotations

from typing import Literal

from vector.memory.extraction import MISSION_RULE, PLAN_RULE
from vector.memory.models import USER_EPISTEMIC, Candidate
from vector.memory.text import canonical
from vector.persistence.models import MemoryRecord

Decision = Literal["same", "supersede", "conflict"]
RESOLUTIONS = ("keep_both", "prefer_a", "prefer_b")


def decide(candidate: Candidate, existing: MemoryRecord) -> Decision:
    if canonical(candidate.value or candidate.content) == canonical(
        existing.value or existing.content
    ):
        return "same"
    if candidate.kind == "current_objective":
        return "supersede"
    if (
        candidate.rule == MISSION_RULE
        and candidate.epistemic == "system_record"
        and existing.epistemic == "system_record"
        and existing.provenance.get("rule") == MISSION_RULE
    ):
        return "supersede"
    if (
        candidate.rule == PLAN_RULE
        and candidate.epistemic == "system_record"
        and existing.provenance.get("rule") == PLAN_RULE
    ):
        return "supersede"  # a newer verified result of the same objective replaces the older
    if (
        candidate.update_cue
        and candidate.epistemic in USER_EPISTEMIC
        and existing.epistemic not in ("user_confirmed",)
    ):
        return "supersede"
    if candidate.update_cue and candidate.epistemic == "user_confirmed":
        return "supersede"
    return "conflict"
