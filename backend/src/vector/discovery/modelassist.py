"""Model-assisted reasoning, library side (Day 18): prompts and strict validation.

The library never calls a model. The service sends :func:`prompt` through the Model Router
(routing policy, privacy, budgets and Guardian all apply) and passes the raw text to a
``parse_*`` function, which accepts only JSON that refers to the project's own ids and
variables. What survives is labelled ``origin: model`` and stays a proposal:

* **hypotheses**: each needs a statement, a rationale, assumptions, predictions and an
  uncertainty level; certainty or novelty wording is rejected; cited knowledge ids must exist.
  Support is *not* taken from the model: a cited item counts as supporting only if a rule
  check agrees (same variable pair, matching direction); the model's citations are kept
  separately with the check result. Causal statements get the standard causal assumptions.
* **understanding**: extracted variables and relationships must be grounded in the text
  (their labels appear in it); ungrounded elements are rejected and listed.
* **critique**: criticisms must use a known category and target an existing id.

Anything invalid is reported with reasons so the caller can ask once for a repair or fall back
to the rule-based result.
"""

from __future__ import annotations

import json
import re
from typing import Any

from vector.discovery.causal import ASSUMPTIONS, CAUSAL_WORDS
from vector.discovery.critic import CATEGORIES, CERTAINTY, NOVELTY

LABEL = "HYPOTHESIS (model-proposed, unverified; not a finding)"
MAX_MODEL_HYPOTHESES = 8
_DIR = {"increase": "positive", "decrease": "negative", "none": "none"}
_SIGN_POL = {"positive": "increase", "negative": "decrease", "none": "null"}

SYSTEM = (
    "You assist a scientific reasoning system. You propose; you never conclude. Everything you "
    "return is recorded as an unverified proposal and checked by rules. Use only the ids and "
    "variables given. Do not state anything as proven, established, certain or new; do not "
    "claim discoveries. Do not invent measurements, sources or results. Say what is uncertain. "
    "Answer with a single JSON object and nothing else."
)

TASKS = {
    "hypotheses": (
        "Propose up to {n} competing hypotheses that could explain the open questions and gaps "
        "below, going beyond the listed rule-based ones (different mechanisms, moderators, "
        "omitted variables, measurement explanations). For each give: statement; rationale "
        "(the scientific reasoning, citing knowledge ids); variables (identifiers from the list, "
        "or new ones you must flag in new_variables); predictions (each with statement, the two "
        "variables it concerns and direction increase|decrease|none|other); assumptions (at "
        "least one); uncertainty (low|medium|high) with uncertainty_reason; cites (knowledge "
        "ids); causal (true if it claims causation). Return "
        '{{"hypotheses": [...]}}. Write statements in {language}.'
    ),
    "understanding": (
        "From the text below, list the variables (label exactly as written in the text, role "
        "outcome|factor|condition), the relationships stated (source and target labels, "
        "direction increase|decrease|null|unspecified, claim_type causal|associational, "
        "asserted_as observation|question|supposition) and ambiguities (kind, text). Return "
        '{{"variables": [...], "relationships": [...], "ambiguities": [...]}}.'
    ),
    "critique": (
        "Critically review the project below as an independent scientific critic. Look for "
        "logical errors, unsupported assumptions, alternative explanations, overconfidence and "
        "missing evidence that the listed rule-based criticisms do not already cover. Each "
        "criticism: category (one of {categories}), severity (high|medium|low), target (a "
        "hypothesis or knowledge id from the project, or 'project'), message, suggestion. "
        'Return {{"criticisms": [...]}} (at most 10). Write in {language}.'
    ),
}


class ModelOutputError(Exception):
    def __init__(self, errors: list[str]) -> None:
        super().__init__("; ".join(errors[:4]))
        self.errors = errors


def _ctx_state(state: dict[str, Any], limit: int = 12_000) -> dict[str, Any]:
    k = state["knowledge_map"]
    ctx = {
        "objective": state["spec"]["objective"][:1000],
        "domain": state["spec"]["domain"],
        "knowledge": [
            {
                "id": i["id"],
                "kind": i["kind"],
                "statement": i["statement"][:240],
                "variables": i["variables"],
                "polarity": i["polarity"],
                "design": i.get("design"),
                "conditions": i["conditions"][:120],
            }
            for i in k["items"][:60]
        ],
        "variables": list(k["variables"])[:60],
        "glossary": state["spec"].get("glossary", {}),
        "gaps": [
            {"id": g["id"], "kind": g["kind"], "statement": g["statement"][:200]}
            for g in state["gaps"][:25]
        ],
        "hypotheses": [
            {"id": h["id"], "statement": h["statement"][:200], "status": h["status"]}
            for h in state["hypotheses"]
            if h["status"] != "superseded"
        ][:40],
    }
    text = json.dumps(ctx, ensure_ascii=False)
    while len(text) > limit and ctx["knowledge"]:
        ctx["knowledge"] = ctx["knowledge"][: len(ctx["knowledge"]) * 3 // 4]
        text = json.dumps(ctx, ensure_ascii=False)
    return ctx


def prompt(
    task: str,
    *,
    state: dict[str, Any] | None = None,
    text: str = "",
    language: str = "en",
    extra: dict[str, Any] | None = None,
) -> str:
    lang = "Arabic" if language == "ar" else "English"
    head = TASKS[task].format(
        n=MAX_MODEL_HYPOTHESES, language=lang, categories="|".join(CATEGORIES)
    )
    body: dict[str, Any] = {}
    if state is not None:
        body["project"] = _ctx_state(state)
    if text:
        body["text"] = text[:8000]
    if extra:
        body.update(extra)
    return head + "\n\n" + json.dumps(body, ensure_ascii=False)


def repair_prompt(errors: list[str]) -> str:
    return (
        "Your answer was rejected for these reasons:\n- "
        + "\n- ".join(errors[:10])
        + "\nReturn the corrected single JSON object only."
    )


def _json(raw: str) -> dict[str, Any]:
    t = raw.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", t, re.S)
    if fence:
        t = fence.group(1)
    start, end = t.find("{"), t.rfind("}")
    if start < 0 or end <= start:
        raise ModelOutputError(["no JSON object found"])
    try:
        data = json.loads(t[start : end + 1])
    except json.JSONDecodeError as exc:
        raise ModelOutputError([f"invalid JSON: {exc.msg}"]) from exc
    if not isinstance(data, dict):
        raise ModelOutputError(["the answer must be a JSON object"])
    return data


def _strs(v: Any, n: int, size: int = 400) -> list[str]:
    if not isinstance(v, list):
        return []
    return [str(x)[:size] for x in v if isinstance(x, str | int | float) and str(x).strip()][:n]


def _ident(x: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,23}", x))


def parse_hypotheses(raw: str, state: dict[str, Any]) -> dict[str, Any]:
    """Validate a model's hypotheses. Returns ``{"accepted": [...], "rejected": [...]}`` of
    *candidates* (not yet numbered); raises :class:`ModelOutputError` if nothing usable."""
    data = _json(raw)
    hs = data.get("hypotheses")
    if not isinstance(hs, list) or not hs:
        raise ModelOutputError(['"hypotheses" must be a non-empty list'])
    items = {i["id"]: i for i in state["knowledge_map"]["items"]}
    known_vars = set(state["knowledge_map"]["variables"])
    existing = {re.sub(r"\W+", " ", h["statement"].lower()).strip() for h in state["hypotheses"]}
    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    for n, h in enumerate(hs[: MAX_MODEL_HYPOTHESES * 2], 1):
        why: list[str] = []
        if not isinstance(h, dict):
            rejected.append({"index": n, "reasons": ["not an object"]})
            continue
        statement = str(h.get("statement") or "").strip()[:1000]
        rationale = str(h.get("rationale") or "").strip()[:2000]
        if len(statement) < 8:
            why.append("statement missing or too short")
        if len(rationale) < 15:
            why.append("rationale missing or too short")
        for field, value in (("statement", statement), ("rationale", rationale)):
            m = CERTAINTY.search(value) or NOVELTY.search(value)
            if m:
                why.append(f"{field} uses certainty or novelty wording ('{m.group(0)}')")
        assumptions = _strs(h.get("assumptions"), 10)
        if not assumptions:
            why.append("no assumptions stated")
        unc = str(h.get("uncertainty") or "").lower()
        if unc not in ("low", "medium", "high"):
            why.append("uncertainty must be low, medium or high")
        cites = _strs(h.get("cites"), 12, 60)
        bad = [c for c in cites if c not in items]
        if bad:
            why.append(f"cites unknown knowledge ids {bad}")
        variables = [v for v in _strs(h.get("variables"), 12, 30) if _ident(v)]
        new_vars = [v for v in variables if v not in known_vars]
        flagged = set(_strs(h.get("new_variables"), 12, 30))
        if [v for v in new_vars if v not in flagged]:
            why.append(
                f"variables {sorted(set(new_vars) - flagged)} are not in the project and "
                "not flagged in new_variables"
            )
        key = re.sub(r"\W+", " ", statement.lower()).strip()
        if key in existing:
            why.append("duplicates an existing hypothesis")
        preds: list[dict[str, Any]] = []
        for p in h.get("predictions") or []:
            if not isinstance(p, dict) or not str(p.get("statement") or "").strip():
                continue
            pv = [v for v in _strs(p.get("variables"), 2, 30) if _ident(v)]
            direction = str(p.get("direction") or "other").lower()
            if len(pv) == 2 and direction in _DIR and set(pv) <= known_vars:
                a, b = pv
                preds.append(
                    {
                        "kind": "sign",
                        "variables": [a, b],
                        "expected": _DIR[direction],
                        "statement": str(p["statement"])[:400],
                    }
                )
            else:
                preds.append(
                    {
                        "kind": "semantic",
                        "variables": pv,
                        "observable": str(p["statement"])[:200].lower(),
                        "statement": str(p["statement"])[:400],
                    }
                )
        if not preds:
            why.append("no usable prediction (statement required)")
        if why:
            rejected.append({"index": n, "statement": statement[:200], "reasons": why})
            continue
        existing.add(key)
        causal = bool(h.get("causal")) or bool(CAUSAL_WORDS.search(statement))
        # rule check of the model's citations: support only where the record agrees
        supporting, conflicting, cited = [], [], []
        for c in cites:
            it = items[c]
            verdict = "not_checkable"
            for p in preds:
                if p["kind"] != "sign" or not set(p["variables"]) <= set(it["variables"]):
                    continue
                want = _SIGN_POL[p["expected"]]
                if it["polarity"] == want:
                    verdict = "consistent"
                elif it["polarity"] in ("increase", "decrease", "null"):
                    verdict = "inconsistent"
            cited.append({"item": c, "rule_check": verdict})
            if verdict == "consistent":
                supporting.append(c)
            elif verdict == "inconsistent":
                conflicting.append(c)
        if causal:
            assumptions = [*assumptions, *(a[2] for a in ASSUMPTIONS[:3])][:12]
        accepted.append(
            {
                "rule": "model_generated",
                "origin": "model",
                "label": LABEL,
                "statement": statement,
                "rationale": rationale,
                "mechanism": str(h.get("mechanism") or "")[:600] or None,
                "variables": variables,
                "new_variables": new_vars,
                "assumptions": assumptions,
                "predictions": preds[:6],
                "uncertainty": {
                    "level": unc,
                    "reason": str(h.get("uncertainty_reason") or "")[:400],
                },
                "supporting": supporting,
                "conflicting": conflicting,
                "model_citations": cited,
                "causal_claim": causal,
                "explanations": [rationale[:300]],
            }
        )
    if not accepted:
        raise ModelOutputError(
            [f"hypothesis {r['index']}: {', '.join(r['reasons'])}" for r in rejected][:10]
            or ["no hypothesis was usable"]
        )
    return {"accepted": accepted[:MAX_MODEL_HYPOTHESES], "rejected": rejected}


def parse_understanding(raw: str, text: str) -> dict[str, Any]:
    data = _json(raw)
    low = text.lower()
    out: dict[str, Any] = {"variables": [], "relationships": [], "ambiguities": [], "rejected": []}
    labels: set[str] = set()
    for v in data.get("variables") or []:
        if not isinstance(v, dict):
            continue
        lab = str(v.get("label") or "").strip()[:80]
        if lab and lab.lower() in low:
            role = str(v.get("role") or "unknown")
            out["variables"].append(
                {
                    "label": lab,
                    "role": role if role in ("outcome", "factor", "condition") else "unknown",
                    "origin": "model",
                }
            )
            labels.add(lab.lower())
        elif lab:
            out["rejected"].append(
                {"element": f"variable '{lab}'", "reason": "not found in the text"}
            )
    for r in data.get("relationships") or []:
        if not isinstance(r, dict):
            continue
        s, t = str(r.get("source") or "").strip(), str(r.get("target") or "").strip()
        if s.lower() in low and t.lower() in low and s and t and s.lower() != t.lower():
            out["relationships"].append(
                {
                    "source_label": s[:80],
                    "target_label": t[:80],
                    "direction": r.get("direction")
                    if r.get("direction") in ("increase", "decrease", "null", "unspecified")
                    else "unspecified",
                    "claim_type": r.get("claim_type")
                    if r.get("claim_type") in ("causal", "associational")
                    else "unspecified",
                    "asserted_as": r.get("asserted_as")
                    if r.get("asserted_as") in ("observation", "question", "supposition")
                    else "observation",
                    "origin": "model",
                }
            )
        elif s or t:
            out["rejected"].append(
                {"element": f"relationship '{s}' → '{t}'", "reason": "a label is not in the text"}
            )
    for a in data.get("ambiguities") or []:
        if isinstance(a, dict) and str(a.get("text") or "").strip():
            out["ambiguities"].append(
                {
                    "kind": str(a.get("kind") or "model")[:40],
                    "text": str(a["text"])[:400],
                    "origin": "model",
                }
            )
    if not (out["variables"] or out["relationships"] or out["ambiguities"]):
        raise ModelOutputError(["nothing grounded in the text was returned"])
    out["ambiguities"] = out["ambiguities"][:20]
    return out


def parse_critique(raw: str, state: dict[str, Any]) -> list[dict[str, Any]]:
    data = _json(raw)
    cs = data.get("criticisms")
    if not isinstance(cs, list):
        raise ModelOutputError(['"criticisms" must be a list'])
    ids = {h["id"] for h in state["hypotheses"]} | {
        i["id"] for i in state["knowledge_map"]["items"]
    }
    out, errors = [], []
    for n, c in enumerate(cs[:10], 1):
        if not isinstance(c, dict):
            errors.append(f"criticism {n}: not an object")
            continue
        cat, sev = c.get("category"), c.get("severity")
        target = str(c.get("target") or "project")
        msg = str(c.get("message") or "").strip()
        if cat not in CATEGORIES or sev not in ("high", "medium", "low") or not msg:
            errors.append(f"criticism {n}: needs a known category, a severity and a message")
            continue
        if target != "project" and target not in ids:
            errors.append(f"criticism {n}: unknown target {target}")
            continue
        out.append(
            {
                "category": cat,
                "severity": sev,
                "target": target,
                "message": msg[:600],
                "evidence": [],
                "suggestion": str(c.get("suggestion") or "")[:400],
            }
        )
    if not out and errors:
        raise ModelOutputError(errors)
    return out
