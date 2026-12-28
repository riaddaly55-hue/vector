"""Spoken approvals: a yes or no from the person in the room, for low-risk steps only.

Guardian stays the authority. It decides that a step needs the owner; this module only turns a
spoken answer into the same decision the owner would make on the card. What makes an answer count:

- the step's risk is at most ``R2`` and it does not come from outside content; anything higher is
  decided on the card on the screen, never by voice;
- "yes" must come with the **one-time word shown on the screen** for this question. VECTOR never
  says that word, so neither its own voice nor a recording of the owner can approve anything;
- the answer was not spoken while VECTOR was talking;
- a "yes" without the word is asked for once more; after that, or after ``TTL_S``, only the card
  can decide. "No" needs no word: refusing is always safe.
"""

from __future__ import annotations

import secrets
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from vector.voice import commands

VOICE_MAX_RISK = 2  # R0..R2
TTL_S = 45.0
TRIES = 2
# words a recognizer writes reliably and that are not used in commands
WORDS = {
    "en": (
        "copper", "orange", "window", "garden", "silver", "tiger", "coffee", "mountain", "river",
        "purple", "banana", "winter", "lemon", "camel", "pepper", "island",
    ),
    "ar": (
        "برتقال", "قمر", "شباك", "جنينة", "نحاس", "قهوة", "جبل", "بحر", "ليمون", "جمل",
        "موز", "شمسية", "كرسي", "قلم", "فلفل", "بطيخ",
    ),
}  # fmt: skip


@dataclass(frozen=True)
class StepInfo:
    """A step that waits for the owner, as Guardian knows it."""

    approval_id: str
    execution_id: str
    run_id: str | None
    tool: str
    risk: int  # effective: never below the risk of its capabilities
    outside: bool  # derived from web pages, papers or other outside content
    summary: str = ""


@dataclass(frozen=True)
class Ask:
    approval_id: str
    step: StepInfo
    tool: str
    what: str  # how the step is called when it is said aloud
    word: str
    by_voice: bool
    until: float

    def event(self) -> dict[str, Any]:
        """For the interface, which shows the word; it is never spoken or logged."""
        return {
            "type": "approval.ask",
            "approval_id": self.approval_id,
            "tool": self.tool,
            "risk": f"R{self.step.risk}",
            "summary": self.step.summary[:300],
            "by_voice": self.by_voice,
            "word": self.word if self.by_voice else None,
            "expires_s": TTL_S if self.by_voice else None,
        }


class ApprovalPort(Protocol):
    def step(self, execution_id: str, run_id: str | None) -> StepInfo | None: ...

    def decide(self, step: StepInfo, approve: bool) -> bool:
        """Tell Guardian; False when the approval is no longer open."""
        ...

    async def run(self, step: StepInfo) -> dict[str, Any]:
        """Run the approved step (and the rest of its plan); a terminal ``chat.*`` event."""
        ...


Verdict = Literal["yes", "no", "again", "card", "none"]


class ApprovalDesk:
    """The one open question of a session."""

    def __init__(
        self, port: ApprovalPort | None, *, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._port = port
        self._clock = clock
        self._tries = 0
        self.open: Ask | None = None  # can be answered aloud now
        self.shown: Ask | None = None  # on the interface's card, whatever its risk

    def begin(self, error: dict[str, Any], lang: str) -> Ask | None:
        execution = error.get("execution_id")
        run = error.get("run_id")
        if self._port is None or not isinstance(execution, str):
            return None
        step = self._port.step(execution, run if isinstance(run, str) else None)
        if step is None:
            return None
        ask = Ask(
            approval_id=step.approval_id,
            step=step,
            tool=step.tool,
            what=_name(step.tool, lang),
            word=secrets.choice(WORDS["ar" if lang == "ar" else "en"]),
            by_voice=step.risk <= VOICE_MAX_RISK and not step.outside,
            until=self._clock() + TTL_S,
        )
        self._tries = 0
        self.open = ask if ask.by_voice else None
        self.shown = ask
        return ask

    def answer(self, text: str, *, near_speech: bool) -> Verdict:
        """What the words mean for the open question; ``none`` when they are not an answer."""
        ask = self.open
        if ask is None:
            return "none"
        said = commands.answer(text)
        if said is None:
            return "none"
        if self._clock() > ask.until:
            return "card"
        if near_speech:
            return "again"
        if said == "no":
            return "no"
        if commands.says(text, ask.word):
            return "yes"
        self._tries += 1
        return "again" if self._tries < TRIES else "card"

    def close(self) -> Ask | None:
        ask, self.open = self.open, None
        return ask

    def take(self, approval_id: str) -> Ask | None:
        """The shown question, once the owner has pressed a button of its card."""
        ask = self.shown
        if ask is None or ask.approval_id != approval_id:
            return None
        self.open = self.shown = None
        return ask

    async def decide(self, ask: Ask, approve: bool) -> bool:
        return self._port is not None and self._port.decide(ask.step, approve)

    def run(self, ask: Ask) -> Awaitable[dict[str, Any]]:
        assert self._port is not None
        return self._port.run(ask.step)


_NAMES = {
    "home": ("a change at home", "تغيير في البيت"),
    "research": ("going online for sources", "البحث على النت"),
    "web": ("going online", "الدخول على النت"),
    "file": ("a change to a file", "تعديل في ملف"),
    "document": ("a change to a document", "تعديل في مستند"),
    "memory": ("a change in memory", "تعديل في الذاكرة"),
    "programming": ("running code", "تشغيل كود"),
}


def _name(tool: str, lang: str) -> str:
    """A tool as it is called aloud: never its id."""
    en, ar = _NAMES.get(tool.split(".")[0], ("this step", "الخطوة دي"))
    return ar if lang == "ar" else en
