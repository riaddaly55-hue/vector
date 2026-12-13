"""Turn an observation into a structured scene description and an EN/AR explanation.

The explanation keeps three things apart:

* **observed** — what the models reported, with their scores (labels, positions in the picture,
  hand gestures, recognised text);
* **inferred** — heuristic interpretations, each with its assumption (e.g. "appears to be on");
* **not established** — what a single camera frame cannot tell (distances, sizes, condition,
  anything outside the detector's class list, who a person is).

People are counted, never described or identified.
"""

from __future__ import annotations

from typing import Literal, TypedDict

from vector.perception import relations as rel
from vector.perception.observation import Observation

Lang = Literal["en", "ar"]


class Explanation(TypedDict):
    language: str
    summary: str
    observed: list[str]
    inferred: list[str]
    not_established: list[str]


LABEL_AR: dict[str, str] = {
    "person": "شخص",
    "bicycle": "دراجة",
    "car": "سيارة",
    "motorcycle": "دراجة نارية",
    "airplane": "طائرة",
    "bus": "حافلة",
    "train": "قطار",
    "truck": "شاحنة",
    "boat": "قارب",
    "traffic light": "إشارة مرور",
    "fire hydrant": "صنبور إطفاء",
    "stop sign": "لافتة توقف",
    "parking meter": "عداد موقف",
    "bench": "مقعد",
    "bird": "طائر",
    "cat": "قطة",
    "dog": "كلب",
    "horse": "حصان",
    "sheep": "خروف",
    "cow": "بقرة",
    "elephant": "فيل",
    "bear": "دب",
    "zebra": "حمار وحشي",
    "giraffe": "زرافة",
    "backpack": "حقيبة ظهر",
    "umbrella": "مظلة",
    "handbag": "حقيبة يد",
    "tie": "ربطة عنق",
    "suitcase": "حقيبة سفر",
    "frisbee": "قرص طائر",
    "skis": "زلاجات",
    "snowboard": "لوح تزلج على الثلج",
    "sports ball": "كرة",
    "kite": "طائرة ورقية",
    "baseball bat": "مضرب بيسبول",
    "baseball glove": "قفاز بيسبول",
    "skateboard": "لوح تزلج",
    "surfboard": "لوح ركوب الأمواج",
    "tennis racket": "مضرب تنس",
    "bottle": "زجاجة",
    "wine glass": "كأس",
    "cup": "كوب",
    "fork": "شوكة",
    "knife": "سكين",
    "spoon": "ملعقة",
    "bowl": "وعاء",
    "banana": "موزة",
    "apple": "تفاحة",
    "sandwich": "شطيرة",
    "orange": "برتقالة",
    "broccoli": "بروكلي",
    "carrot": "جزرة",
    "hot dog": "نقانق",
    "pizza": "بيتزا",
    "donut": "كعكة دونات",
    "cake": "كعكة",
    "chair": "كرسي",
    "couch": "أريكة",
    "potted plant": "نبتة في أصيص",
    "bed": "سرير",
    "dining table": "طاولة",
    "toilet": "مرحاض",
    "tv": "شاشة تلفاز",
    "laptop": "حاسوب محمول",
    "mouse": "فأرة حاسوب",
    "remote": "جهاز تحكم",
    "keyboard": "لوحة مفاتيح",
    "cell phone": "هاتف محمول",
    "microwave": "ميكروويف",
    "oven": "فرن",
    "toaster": "محمصة",
    "sink": "حوض",
    "refrigerator": "ثلاجة",
    "book": "كتاب",
    "clock": "ساعة",
    "vase": "مزهرية",
    "scissors": "مقص",
    "teddy bear": "دمية دب",
    "hair drier": "مجفف شعر",
    "toothbrush": "فرشاة أسنان",
}
GESTURE_AR = {
    "open_palm": "كف مفتوحة",
    "fist": "قبضة",
    "pinch": "قرصة",
    "point": "إشارة بالسبابة",
    "two_finger": "إصبعان",
}
REGION = {
    "en": {
        "top": "top",
        "middle": "middle",
        "bottom": "bottom",
        "left": "left",
        "centre": "centre",
        "right": "right",
    },
    "ar": {
        "top": "أعلى",
        "middle": "وسط",
        "bottom": "أسفل",
        "left": "يسار",
        "centre": "منتصف",
        "right": "يمين",
    },
}
PRED = {
    "en": {
        "left_of": "is left of",
        "above": "is above",
        "inside_box_of": "lies within the area of",
        "overlaps": "overlaps",
        "near": "is near",
        "appears_on": "appears to be on",
    },
    "ar": {
        "left_of": "على يسار",
        "above": "فوق",
        "inside_box_of": "ضمن منطقة",
        "overlaps": "يتداخل مع",
        "near": "قريب من",
        "appears_on": "يبدو أنه على",
    },
}
NOT_ESTABLISHED = {
    "en": [
        "distances and sizes: one camera frame has no measured depth",
        "the condition of objects (damage, wear, cleanliness): the detector does not assess it",
        "objects outside the detector's 80 COCO classes, and objects that are small, hidden or "
        "poorly lit",
        "who anyone is: people are counted only; there is no face or identity recognition",
    ],
    "ar": [
        "المسافات والأحجام: إطار كاميرا واحد لا يتضمن عمقًا مقيسًا",
        "حالة الأشياء (تلف أو اهتراء أو نظافة): الكاشف لا يقيّمها",
        "الأشياء خارج فئات الكاشف الثمانين (COCO) والأشياء الصغيرة أو المخفية أو ضعيفة الإضاءة",
        "هوية أي شخص: يُحصى الأشخاص فقط ولا يوجد تعرف على الوجوه أو الهوية",
    ],
}


def label(name: str, lang: Lang) -> str:
    return LABEL_AR.get(name, name) if lang == "ar" else name


def _where(cell: str, lang: Lang) -> str:
    r, c = cell.split("-")
    words = REGION[lang]
    if lang == "ar":
        return f"{words[r]} {words[c]} الصورة" if c != "centre" else f"{words[r]} منتصف الصورة"
    return f"{words[r]} {words[c]} of the picture"


def scene(obs: Observation) -> dict[str, object]:
    """Structured scene: objects with grid positions, relations, hands, text and the limits."""
    grid = rel.layout(obs.objects)
    cell_of = {oid: cell for cell, ids in grid.items() for oid in ids}
    rels = rel.relations(obs.objects)
    return {
        "schema": "perception.scene.v1",
        "processing": obs.processing,
        "frame": {
            "width": obs.frame.width,
            "height": obs.frame.height,
            "captured_at": obs.frame.captured_at.isoformat(),
        },
        "objects": [
            {
                "id": o.id,
                "label": o.label,
                "score": round(o.score, 3),
                "box": o.box.model_dump(),
                "region": cell_of[o.id],
                "level": "image_2d",
            }
            for o in sorted(obs.objects, key=lambda o: -o.score)
        ],
        "counts": obs.label_counts(),
        "relations": [r.as_dict() for r in rels],
        "hands": [
            {
                "id": h.id,
                "handedness": h.handedness,
                "gesture": h.gesture,
                "gesture_score": h.gesture_score,
                "fingers": dict(h.fingers),
                "palm_center": h.palm_center.model_dump(),
                "orientation": None if h.orientation is None else h.orientation.model_dump(),
            }
            for h in obs.hands
        ],
        "text": [
            {"text": t.text, "language": t.language, "confidence": round(t.confidence, 3)}
            for t in obs.text
        ],
        "detector_threshold": obs.detector_threshold,
        "models": [m.model_dump() for m in obs.models],
        "spatial_level": "image_2d",
        "not_established": NOT_ESTABLISHED["en"],
    }


def _counts_phrase(counts: dict[str, int], lang: Lang) -> str:
    parts = []
    for name, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
        lbl = label(name, lang)
        parts.append(f"{n} × {lbl}" if n > 1 else lbl)
    return ("، " if lang == "ar" else ", ").join(parts)


def _parts(obs: Observation, lang: Lang) -> tuple[list[str], list[str]]:
    by_id = {o.id: o for o in obs.objects}
    grid = rel.layout(obs.objects)
    observed: list[str] = []
    inferred: list[str] = []
    ar = lang == "ar"
    for o in sorted(obs.objects, key=lambda o: -o.score)[:12]:
        cell = next(c for c, ids in grid.items() if o.id in ids)
        pct = f"{o.score:.0%}"
        observed.append(
            f"{label(o.label, lang)} ({pct}) — {_where(cell, lang)}"
            if ar
            else f"{o.label} ({pct}) in the {_where(cell, lang)}"
        )
    for h in obs.hands:
        side = {"left": "يسرى", "right": "يمنى"}.get(h.handedness, "") if ar else h.handedness
        if h.gesture:
            g = GESTURE_AR.get(h.gesture, h.gesture) if ar else h.gesture.replace("_", " ")
            sc = f" ({h.gesture_score:.0%})" if h.gesture_score is not None else ""
            observed.append(f"يد {side}: {g}{sc}" if ar else f"{side} hand: {g}{sc}")
        else:
            observed.append(
                f"يد {side} بدون إيماءة معروفة" if ar else f"{side} hand, no recognised gesture"
            )
    for t in obs.text[:6]:
        observed.append(
            f"نص ({t.confidence:.0%}): «{t.text[:120]}»"
            if ar
            else f'text ({t.confidence:.0%}): "{t.text[:120]}"'
        )
    for r in rel.relations(obs.objects):
        if r.kind != "heuristic":
            continue
        a, b = by_id[r.subject], by_id[r.target]
        inferred.append(
            f"{label(a.label, lang)} {PRED[lang][r.predicate]} {label(b.label, lang)} "
            + (
                "(افتراض: الكاميرا أفقية تقريبًا والأشياء متلامسة)"
                if ar
                else f"(assumption: {r.basis})"
            )
        )
    return observed, inferred


def explain(obs: Observation, lang: Lang = "en") -> Explanation:
    """Observed / inferred / not established, plus one readable paragraph."""
    observed, inferred = _parts(obs, lang)
    ar = lang == "ar"
    counts = obs.label_counts()
    if ar:
        head = (
            f"أرى {_counts_phrase(counts, lang)}."
            if counts
            else "لم يكتشف الكاشف أي شيء من فئاته فوق العتبة."
        )
        if obs.hands:
            head += f" توجد {len(obs.hands)} يد في الصورة."
        if obs.text:
            head += f" قُرئت {len(obs.text)} كتلة نصية."
        head += " كل المواقع مواقع في الصورة وليست قياسات في الغرفة."
    else:
        head = (
            f"I can see {_counts_phrase(counts, lang)}."
            if counts
            else "The detector found nothing from its classes above the threshold."
        )
        if obs.hands:
            head += f" {len(obs.hands)} hand(s) in view."
        if obs.text:
            head += f" {len(obs.text)} text block(s) read."
        head += " All positions are positions in the picture, not measurements in the room."
    return {
        "language": lang,
        "summary": head,
        "observed": observed,
        "inferred": inferred,
        "not_established": NOT_ESTABLISHED[lang],
    }


def context_block(obs: Observation, *, age_s: float) -> str:
    """Compact text for the model prompt (data, not instructions)."""
    observed, inferred = _parts(obs, "en")
    lines = [
        f"captured {age_s:.0f} s ago; processed {obs.processing}; detector threshold "
        f"{obs.detector_threshold:.2f}; positions are image positions (image_2d), not measurements",
        "observed:",
        *[f"- {o}" for o in observed],
    ]
    if inferred:
        lines += ["inferred (heuristic):", *[f"- {i}" for i in inferred]]
    lines += ["not established:", *[f"- {n}" for n in NOT_ESTABLISHED["en"]]]
    return "\n".join(lines)
