"""Core ↔ camera perception (Day 5, ADR-0026).

The Core recognises perception requests deterministically (``vector.perception.intent``). For
"observe my environment" or "read this" it asks the injected :class:`PerceptionPort` to open a
request, sends a ``perception.request`` event on the chat socket and waits, bounded, for the
browser's observation. The browser never starts the camera by itself: when the camera is off it
shows the request and the user starts the camera or declines. A decline or a timeout produces an
honest notice; nothing is guessed.

Later messages in the conversation get the latest observation as a ``<visual_observation>`` data
block in the system prompt, so a model answer about the scene is grounded in what was actually
detected (and in what was not established).

The Core never imports the tool service or Guardian; the API wires the port.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from vector.perception import explain as EX
from vector.perception.intent import PerceptionIntent
from vector.perception.intent import read as read_intent
from vector.perception.observation import Observation

__all__ = ["PerceptionIntent", "PerceptionPort", "Seen", "answer", "model_answer", "read_intent"]


@dataclass
class Seen:
    """An observation as the Core receives it."""

    observation: Observation
    age_s: float


@dataclass
class Outcome:
    seen: Seen | None
    reason: str  # "" when an observation arrived; otherwise declined | timeout | disabled ...


class PerceptionPort(Protocol):
    @property
    def enabled(self) -> bool: ...

    @property
    def wait_s(self) -> float: ...

    def latest(self, conversation_id: str) -> Seen | None: ...

    def open(self, kind: str, language: str, conversation_id: str) -> Any: ...

    def request_id(self, pending: Any) -> str: ...

    async def wait(self, pending: Any) -> Outcome: ...


def answer(kind: str, seen: Seen, lang: str) -> str:
    """The rules answer for an observation (``observe`` or ``read_text``)."""
    obs = seen.observation
    ar = lang == "ar"
    if kind == "read_text":
        if not obs.text:
            return (
                "لم أتعرف على أي نص في الصورة. قرّب النص من الكاميرا وأضئه جيدًا ثم حاول مرة أخرى."
                if ar
                else "I did not recognise any text in the picture. Hold the text closer to the "
                "camera, with good light, and try again."
            )
        head = (
            "النص الذي قرأته (التعرف الضوئي على الحروف، محلي):"
            if ar
            else ("Text I read (OCR, processed locally):")
        )
        lines = [head]
        for t in obs.text:
            lines.append(
                f"- «{t.text}» ({t.confidence:.0%})" if ar else f'- "{t.text}" ({t.confidence:.0%})'
            )
        lines.append(
            "قد يحتوي التعرف الضوئي على أخطاء؛ النص الأصلي هو المرجع."
            if ar
            else "OCR can contain errors; the original text is the reference."
        )
        return "\n".join(lines)
    ex = EX.explain(obs, "ar" if ar else "en")
    lines = [ex["summary"]]
    observed = ex["observed"]
    if observed:
        lines += ["", "ما رصدته:" if ar else "Observed:", *[f"- {o}" for o in observed]]
    inferred = ex["inferred"]
    if inferred:
        lines += [
            "",
            "استنتاجات تقريبية:" if ar else "Inferred (heuristic):",
            *[f"- {i}" for i in inferred],
        ]
    lines += [
        "",
        "غير مؤكد:" if ar else "Not established:",
        *[f"- {n}" for n in ex["not_established"]],
    ]
    return "\n".join(lines)


# objects the detector reports that are surfaces or people, never "the object" to model
_NOT_TARGETS = {"person", "dining table", "bed", "couch", "chair", "bench", "toilet", "tv"}


def model_answer(seen: Seen | None, lang: str) -> str:
    """'Show me the object on the table in 3D': say what is known and what is missing."""
    ar = lang == "ar"
    if seen is None:
        return (
            "لا توجد ملاحظة حديثة من الكاميرا. اطلب مني أولًا «لاحظ محيطي» بعد تشغيل الكاميرا، "
            "ثم أخبرني أي شيء تقصد."
            if ar
            else "I have no recent camera observation. Ask me to observe your environment first "
            "(with the camera on), then tell me which object you mean."
        )
    cands = [o for o in seen.observation.objects if o.label not in _NOT_TARGETS]
    names = ", ".join(f"{EX.label(o.label, 'ar' if ar else 'en')} ({o.score:.0%})" for o in cands)
    if ar:
        seen_line = (
            f"الأشياء المرصودة المرشحة: {names}."
            if cands
            else ("لم يرصد الكاشف شيئًا مناسبًا على السطح.")
        )
        return "\n".join(
            [
                seen_line,
                "لا يمكنني بناء نموذج ثلاثي الأبعاد لشيء من إطار كاميرا واحد: لا يوجد عمق مقيس "
                "ولا شكل أو أبعاد، ولن أخترعها.",
                "محرك الواقع حاليًا ينمذج مجموعات التروس من معاملات تحددها أنت (عدد الأسنان، "
                "الموديول). إن كان الشيء ترسًا أو مجموعة تروس فاذكر معاملاته وسأنمذجه.",
                "يمكنني الآن إبراز موقعه في الصورة فقط (ثنائي الأبعاد، وليس قياسًا).",
            ]
        )
    seen_line = (
        f"Candidate objects I observed: {names}."
        if cands
        else ("The detector found no suitable object on a surface.")
    )
    return "\n".join(
        [
            seen_line,
            "I can't build a 3D model of a seen object from one camera frame: there is no measured "
            "depth, shape or size, and I won't invent them.",
            "The Reality Engine currently models gear assemblies from parameters you give "
            "(tooth counts, module). If the object is a gear set, tell me its parameters and "
            "I'll model it.",
            "What I can show now is where it is in the picture (2D, not a measurement).",
        ]
    )


def context_block(seen: Seen) -> str:
    return EX.context_block(seen.observation, age_s=seen.age_s)
