"""Scientific Critic (Day 18): challenge conclusions with structured, rule-based criticism.

The critic does not decide what is true. It looks for the ways a conclusion can outrun its
evidence and returns each problem as a structured criticism::

    {"id": "C3", "category": "overconfidence", "severity": "high", "target": "H4",
     "message": ..., "evidence": [ids it rests on], "suggestion": ...}

Categories:

* ``unsupported_conclusion``: a strong status or claim without qualifying evidence;
* ``overconfidence``: certainty wording; one record or one source; computation only; small
  samples; no significance test; untested competitors behind a well-ranked hypothesis;
* ``unsupported_assumption``: reliance on assumption or hypothesis items, or stated
  assumptions never checked;
* ``logical_error``: circular support, an item counted for and against, mutually exclusive
  hypotheses both supported, support only from predictions a competitor shares (affirming
  the consequent);
* ``causal_overreach``: causal wording without interventional evidence;
* ``alternative_explanation``: open competitors and third variables not excluded;
* ``missing_evidence``: nothing recorded for or against; evidence only people can provide;
* ``scope``: a conclusion stated more generally than the conditions it was observed under;
* ``novelty_claim``: discovery/breakthrough/first-ever wording;
* ``unverified_number``: a number in a claim that no record contains.

``critique_text`` checks a free-text conclusion (an agent's answer, a draft) against the
project, or on its own when there is no project.
"""

from __future__ import annotations

import re
from typing import Any

from vector.discovery import compete
from vector.discovery.causal import CAUSAL_WORDS
from vector.discovery.evidence import VERIFIED

SCHEMA = "discovery.critique.v1"
CATEGORIES = (
    "unsupported_conclusion",
    "overconfidence",
    "unsupported_assumption",
    "logical_error",
    "causal_overreach",
    "alternative_explanation",
    "missing_evidence",
    "scope",
    "novelty_claim",
    "unverified_number",
)
CERTAINTY = re.compile(
    r"\b(proves?|proven|definitely|certainly|undoubtedly|conclusively|unquestionably|"
    r"always|never|beyond doubt|establishes|demonstrates)\b|"
    r"يثبت|ثبت|مؤكد|بالتأكيد|قطعا|حتما|دائما|أبدا|لا شك",
    re.I,
)
NOVELTY = re.compile(
    r"\b(discover(?:y|ed|ies)|breakthrough|first[- ]ever|novel|unprecedented|revolutionary|"
    r"never (?:been )?(?:seen|shown|reported) before)\b|اكتشاف|اكتشفنا|غير مسبوق|لأول مرة|ثوري",
    re.I,
)
STRONG_VERB = re.compile(
    r"\b(shows?|showed|demonstrates?|confirms?|confirmed|establishes|proves?)\b|يثبت|يؤكد|يبين",
    re.I,
)
SMALL_N = 10
NOTE = (
    "Rule-based criticism: it finds where conclusions outrun the recorded evidence. Finding no "
    "issue does not make a conclusion true."
)
_SEVERITY = {"high": 0, "medium": 1, "low": 2}


class _Out:
    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []

    def add(
        self,
        category: str,
        severity: str,
        target: str | None,
        message: str,
        *,
        evidence: list[str] | None = None,
        suggestion: str = "",
        origin: str = "rules",
    ) -> None:
        key = (category, target, message)
        if any((x["category"], x["target"], x["message"]) == key for x in self.items):
            return
        self.items.append(
            {
                "category": category,
                "severity": severity,
                "target": target,
                "message": message[:600],
                "evidence": (evidence or [])[:12],
                "suggestion": suggestion[:400],
                "origin": origin,
            }
        )


def _good(e: dict[str, Any]) -> bool:
    if e.get("computational"):
        return e.get("tool_status") == "completed" and e.get("verification_status") in VERIFIED
    return e.get("source") in ("source", "measurement")


def _hypothesis(o: _Out, state: dict[str, Any], h: dict[str, Any], causal: dict[str, Any]) -> None:
    hid = h["id"]
    items = {i["id"]: i for i in state["knowledge_map"]["items"]}
    ev = [e for e in state.get("evidence", []) if e["hypothesis"] == hid]
    sup = [e for e in ev if e["outcome"] == "supports" and _good(e)]
    con = [e for e in ev if e["outcome"] == "contradicts" and _good(e)]
    strong = h["status"] in ("supported", "confirmed_in_scope")
    evals = state.get("evaluations", {}).get(hid, {})

    # unsupported conclusion / missing evidence
    if strong and not sup:
        o.add(
            "unsupported_conclusion",
            "high",
            hid,
            f"{hid} is {h['status']} but no qualifying evidence record supports it.",
            suggestion="re-open it and record a verified computation, source or measurement",
        )
    if not ev and not h.get("supporting"):
        o.add(
            "missing_evidence",
            "low" if h["status"] == "proposed" else "medium",
            hid,
            f"Nothing recorded supports or contradicts {hid}; it is a proposal only.",
            suggestion="run the executable steps of its plan or record a source",
        )
    needed = (state.get("plans", {}).get(hid) or {}).get("evidence_needed") or []
    if needed and strong:
        o.add(
            "missing_evidence",
            "low",
            hid,
            f"{len(needed)} evidence request(s) in the plan of {hid} remain open "
            "(measurements or sources only people can provide).",
            suggestion=str(needed[0])[:300],
        )

    # overconfidence
    if CERTAINTY.search(h["statement"]):
        o.add(
            "overconfidence",
            "medium",
            hid,
            f"The statement of {hid} uses certainty wording.",
            suggestion="state the claim with its conditions and the evidence it rests on",
        )
    if strong and sup and all(e.get("computational") for e in sup):
        o.add(
            "overconfidence",
            "high",
            hid,
            f"{hid} is supported only by computations on supplied data or models; "
            "computational agreement alone does not establish real-world truth.",
            evidence=[e["id"] for e in sup],
            suggestion="add an independent source or measurement before relying on it",
        )
    if strong and len(sup) == 1:
        o.add(
            "overconfidence",
            "medium",
            hid,
            f"{hid} rests on a single evidence record ({sup[0]['id']}).",
            evidence=[sup[0]["id"]],
            suggestion="seek an independent replication",
        )
    for e in sup:
        n = (e.get("values") or {}).get("n_pairs")
        if isinstance(n, int) and n < SMALL_N:
            o.add(
                "overconfidence",
                "medium",
                hid,
                f"{e['id']} uses only {n} paired observations; an association this small a "
                "sample shows can easily arise by chance.",
                evidence=[e["id"]],
                suggestion=f"collect at least {SMALL_N} or more paired observations",
            )
        if e.get("method") == "statistics" and (e.get("values") or {}).get("p_value") is None:
            o.add(
                "overconfidence",
                "low",
                hid,
                f"{e['id']} has no significance test (p-value unavailable).",
                evidence=[e["id"]],
                suggestion="install the numerical extra or test separately",
            )
    if evals.get("classification") == "well_supported" or strong:
        open_comp = [
            c
            for c in state["hypotheses"]
            if c["id"] in h.get("competing_with", [])
            and c["status"] in ("proposed", "under_investigation", "inconclusive")
        ]
        if open_comp:
            o.add(
                "alternative_explanation",
                "medium",
                hid,
                f"Competitors of {hid} are still open: "
                + ", ".join(c["id"] for c in open_comp[:8])
                + ".",
                evidence=[c["id"] for c in open_comp[:8]],
                suggestion="run a discriminating test before preferring it",
            )

    # assumptions
    weak = [
        i
        for i in h.get("supporting", [])
        if items.get(i, {}).get("kind") in ("assumption", "hypothesis", "unknown")
    ]
    if weak:
        o.add(
            "unsupported_assumption",
            "high" if strong else "medium",
            hid,
            f"{hid} counts {', '.join(weak)} as support, but they are "
            + "/".join(sorted({items[i]["kind"] for i in weak}))
            + " items, not evidence.",
            evidence=weak,
            suggestion="test the assumption or record evidence for it",
        )
    if h.get("assumptions") and strong:
        o.add(
            "unsupported_assumption",
            "low",
            hid,
            f"{hid} states {len(h['assumptions'])} assumption(s) that no record checks: "
            + "; ".join(h["assumptions"][:3]),
            suggestion="list how each assumption could fail and check the most critical one",
        )

    # logical errors
    both = set(h.get("supporting", [])) & set(h.get("conflicting", []))
    if both:
        o.add(
            "logical_error",
            "high",
            hid,
            f"{', '.join(sorted(both))} counted both for and against {hid}.",
            evidence=sorted(both),
        )
    for i in h.get("supporting", []):
        it = items.get(i)
        if it and it["kind"] == "derived":
            roots = [
                d
                for d in it["derived_from"]
                if items.get(d, {}).get("kind") in ("hypothesis", "assumption")
            ]
            if roots:
                o.add(
                    "logical_error",
                    "medium",
                    hid,
                    f"{i} supports {hid} but is derived from unverified {', '.join(roots)} "
                    "(circular or ungrounded support).",
                    evidence=[i, *roots],
                )
    if sup:
        plans = state.get("plans", {})
        shared_only = True
        for e in sup:
            step = next(
                (s for s in (plans.get(hid) or {}).get("steps", []) if s["id"] == e.get("step")),
                None,
            )
            if step is None or step.get("prediction") is None:
                shared_only = False
                break
            pred = h["predictions"][step["prediction"]]
            key = compete._observable(pred)
            rivals = [
                c
                for c in state["hypotheses"]
                if c["id"] in h.get("competing_with", [])
                and c["status"] != "superseded"
                and any(
                    compete._observable(p) == key and compete._expect(p) == compete._expect(pred)
                    for p in c["predictions"]
                )
            ]
            if not rivals:
                shared_only = False
                break
        if shared_only:
            o.add(
                "logical_error",
                "high",
                hid,
                f"Every supporting result for {hid} was also predicted by a competitor, so it "
                "cannot favour {hid} (affirming the consequent).".replace("{hid}", hid),
                evidence=[e["id"] for e in sup],
                suggestion="test a prediction on which the competitors differ",
            )
    # causal overreach and third variables
    for w in causal.get("warnings", []):
        if w["source"] == hid:
            o.add(
                "causal_overreach",
                "high" if strong else "medium",
                hid,
                f"{hid} uses causal wording, but {w['pair'][0]}–{w['pair'][1]} has causal "
                f"status {w['causal_status']}; correlation alone does not establish causation.",
                suggestion="state it as an association or record an experiment",
            )
    vs = sorted(set(h.get("variables", [])))[:2]
    for p in causal.get("pairs", []):
        if (
            len(vs) == 2
            and p["pair"] == vs
            and p["potential_confounders"]
            and h["status"] != "proposed"
        ):
            o.add(
                "alternative_explanation",
                "medium",
                hid,
                f"Third variables linked to both {vs[0]} and {vs[1]}: "
                + ", ".join(c["variable"] for c in p["potential_confounders"][:6])
                + " (confounders or mediators).",
                suggestion="check them (discovery.causal_check) before a causal reading",
            )
    # scope
    if h["status"] == "confirmed_in_scope":
        conds = {
            items[i]["conditions"]
            for i in h.get("supporting", [])
            if items.get(i, {}).get("conditions")
        }
        if conds and not h.get("conditions"):
            o.add(
                "scope",
                "medium",
                hid,
                f"{hid} is stated without conditions, but its support comes from "
                f"{'; '.join(sorted(conds))[:200]}.",
                suggestion="add the conditions to the statement (refine)",
            )
    # contradicting evidence ignored
    if con and h["status"] == "supported":
        o.add(
            "unsupported_conclusion",
            "high",
            hid,
            f"{hid} is supported although {len(con)} verified record(s) contradict it.",
            evidence=[e["id"] for e in con],
        )


def _group_conflicts(o: _Out, state: dict[str, Any]) -> None:
    by_group: dict[str, list[dict[str, Any]]] = {}
    for h in state["hypotheses"]:
        if h["status"] in ("supported", "confirmed_in_scope"):
            by_group.setdefault(h["group"], []).append(h)
    for hs in by_group.values():
        for i, a in enumerate(hs):
            for b in hs[i + 1 :]:
                d = compete.discriminate(a, b, state.get("plans", {}))
                if d["discriminating_predictions"]:
                    o.add(
                        "logical_error",
                        "high",
                        a["id"],
                        f"{a['id']} and {b['id']} are both {a['status']}/{b['status']} but "
                        "predict different outcomes for the same observable; they cannot both "
                        "hold under the same conditions.",
                        evidence=[a["id"], b["id"]],
                        suggestion="re-examine the evidence of both or restrict their scopes",
                    )


def critique(
    state: dict[str, Any],
    causal: dict[str, Any],
    *,
    targets: list[str] | None = None,
) -> dict[str, Any]:
    o = _Out()
    hs = [
        h
        for h in state["hypotheses"]
        if h["status"] != "superseded" and (targets is None or h["id"] in targets)
    ]
    for h in hs:
        _hypothesis(o, state, h, causal)
    if targets is None:
        _group_conflicts(o, state)
        for w in causal.get("warnings", []):
            if w["source"].startswith("K"):
                o.add(
                    "causal_overreach",
                    "low",
                    w["source"],
                    f"Knowledge item {w['source']} uses causal wording, but "
                    f"{w['pair'][0]}–{w['pair'][1]} has causal status {w['causal_status']}.",
                    suggestion="record how it was established (design) or reword it",
                )
    return finish(o.items, scope=targets)


def finish(items: list[dict[str, Any]], *, scope: Any = None) -> dict[str, Any]:
    items = sorted(items, key=lambda x: (_SEVERITY[x["severity"]], x["category"], str(x["target"])))
    for n, x in enumerate(items, 1):
        x["id"] = f"C{n}"
    counts: dict[str, int] = {}
    for x in items:
        counts[x["category"]] = counts.get(x["category"], 0) + 1
    high = sum(1 for x in items if x["severity"] == "high")
    return {
        "schema": SCHEMA,
        "scope": scope,
        "criticisms": items[:120],
        "counts": counts,
        "verdict": "serious_issues" if high else "issues_found" if items else "no_issues_found",
        "note": NOTE,
    }


def critique_text(
    text: str, state: dict[str, Any] | None = None, causal: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Criticise a free-text conclusion; with a project, against its records."""
    o = _Out()
    t = text[:20_000]
    if CERTAINTY.search(t):
        o.add(
            "overconfidence",
            "medium",
            "claim",
            f"Certainty wording ('{CERTAINTY.search(t).group(0)}').",  # type: ignore[union-attr]
            suggestion="qualify the claim with its evidence and conditions",
        )
    if NOVELTY.search(t):
        o.add(
            "novelty_claim",
            "high",
            "claim",
            f"Novelty wording ('{NOVELTY.search(t).group(0)}') without a literature review "  # type: ignore[union-attr]
            "establishing it; gaps are local to the project.",
            suggestion="describe it as untested locally, not as a discovery",
        )
    causal_hit = CAUSAL_WORDS.search(t)
    if state is None:
        if causal_hit:
            o.add(
                "causal_overreach",
                "medium",
                "claim",
                f"Causal wording ('{causal_hit.group(0)}') with no evidence attached.",
                suggestion="state the design that supports it, or say 'is associated with'",
            )
        return finish(o.items, scope="text")
    hyps = {h["id"]: h for h in state["hypotheses"]}
    for hid in dict.fromkeys(re.findall(r"\bH\d{1,3}\b", t)):
        h = hyps.get(hid)
        if h is None:
            o.add(
                "unsupported_conclusion",
                "high",
                hid,
                f"The claim cites {hid}, which does not exist in the project.",
            )
        elif STRONG_VERB.search(t) and h["status"] not in ("supported", "confirmed_in_scope"):
            o.add(
                "unsupported_conclusion",
                "high",
                hid,
                f"The claim presents {hid} as shown, but its status is {h['status']}.",
                suggestion=f"say '{hid} is {h['status']}'",
            )
    labels = {v: v for v in state["knowledge_map"]["variables"]}
    labels.update({k: v for k, v in state["spec"].get("glossary", {}).items()})
    mentioned = [
        v for v, lab in labels.items() if re.search(rf"(?<!\w){re.escape(lab)}(?!\w)", t, re.I)
    ]
    if causal_hit and causal is not None:
        for p in causal.get("pairs", []):
            if set(p["pair"]) <= set(mentioned) and not p["causal_claim_allowed"]:
                o.add(
                    "causal_overreach",
                    "high",
                    "claim",
                    f"The claim uses causal wording about {p['pair'][0]} and {p['pair'][1]}, "
                    f"whose causal status is {p['causal_status']}.",
                    evidence=p["items"][:8],
                    suggestion="state it as an association, or record an experiment",
                )
                if p["potential_confounders"]:
                    o.add(
                        "alternative_explanation",
                        "medium",
                        "claim",
                        "Not excluded: "
                        + ", ".join(c["variable"] for c in p["potential_confounders"][:6])
                        + " (third variables).",
                        evidence=p["items"][:8],
                    )
    known_numbers: set[float] = set()
    for i in state["knowledge_map"]["items"]:
        for m in i["measurements"]:
            known_numbers.add(round(float(m["value"]), 6))
    for e in state.get("evidence", []):
        for v in (e.get("values") or {}).values():
            if isinstance(v, int | float):
                known_numbers.add(round(float(v), 6))
    for d in state["spec"].get("datasets", []):
        for col in d["columns"].values():
            known_numbers.update(round(float(v), 6) for v in col if v is not None)
    for m in re.finditer(r"(?<![\w.])-?\d+(?:\.\d+)?(?![\w.])", t):
        val = float(m.group(0))
        if re.fullmatch(r"(19|20)\d\d", m.group(0)) or val in (0, 1, 2, 3):
            continue
        if not any(abs(val - k) <= 1e-3 * max(1.0, abs(k)) for k in known_numbers):
            o.add(
                "unverified_number",
                "medium",
                "claim",
                f"The number {m.group(0)} does not appear in any record of the project.",
                suggestion="cite the record it comes from or remove it",
            )
    return finish(o.items, scope="text")


def merge_model(result: dict[str, Any], extra: list[dict[str, Any]]) -> dict[str, Any]:
    """Add validated model criticisms (labelled ``origin: model``) and renumber."""
    items = [dict(x) for x in result["criticisms"]] + [dict(x, origin="model") for x in extra]
    merged = finish(items, scope=result.get("scope"))
    merged["model_criticisms"] = len(extra)
    return merged
