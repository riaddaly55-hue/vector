"""Rule-based reading of simple simulation requests (English and Arabic).

Recognises a request only when it names a simulation ("simulate", "simulation", "ODE",
"حاكِ", "محاكاة") and states every part explicitly:

* derivatives as ``dy/dt = <expression>`` (any variable names),
* initial values as ``y(0) = 10`` or ``y0 = 10``,
* the span as ``from t=0 to 5`` / ``for t in [0, 5]`` / ``until t = 5`` / ``من 0 إلى 5``,
* any other ``name = number`` as a parameter.

The result is a ``SimulationSpec`` that has passed validation, or ``None``. Nothing is guessed:
a state without an initial value, an unknown symbol or a missing span gives ``None``.
"""

from __future__ import annotations

import re

from pydantic import ValidationError

from vector.scientific.understand import Interpretation
from vector.simulation import OPERATION
from vector.simulation.spec import SimulationSpec

_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_ARABIC = re.compile("[\u0600-\u06ff]")
_KEYWORD = re.compile(r"\b(simulate|simulation|ode|ivp)\b|حاك|محاكاة", re.IGNORECASE)
_NUM = r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?"
_NAME = r"[A-Za-z][A-Za-z0-9_]{0,23}"
_DERIV = re.compile(
    rf"\bd({_NAME})\s*/\s*d({_NAME})\s*=\s*([^,;]+?)"
    r"(?=(?:,|;|\band\b|\bwith\b|\bfrom\b|\bfor\b|\buntil\b| و | مع | من | حتى |$))"
)
_INIT = re.compile(rf"\b({_NAME})\s*\(\s*({_NUM})\s*\)\s*=\s*({_NUM})|\b({_NAME})0\s*=\s*({_NUM})")
_SPAN = [
    re.compile(rf"\bfrom\s+(?:{_NAME}\s*=\s*)?({_NUM})\s+to\s+({_NUM})", re.IGNORECASE),
    re.compile(rf"\b{_NAME}\s+in\s+\[\s*({_NUM})\s*,\s*({_NUM})\s*\]", re.IGNORECASE),
    re.compile(rf"من\s+(?:{_NAME}\s*=\s*)?({_NUM})\s+(?:إلى|الى|حتى)\s+({_NUM})"),
]
_UNTIL = re.compile(rf"(?:\buntil\b|حتى)\s+(?:{_NAME}\s*=\s*)?({_NUM})", re.IGNORECASE)
_ASSIGN = re.compile(rf"(?<![/\w(])({_NAME})\s*=\s*({_NUM})(?![\w.(])")


def interpret(text: str) -> Interpretation | None:
    t = text.translate(_DIGITS).replace("،", ",").replace("؛", ";").replace("−", "-")
    if not _KEYWORD.search(t):
        return None
    derivs = [(m.group(1), m.group(2), m.group(3).strip()) for m in _DERIV.finditer(t)]
    if not derivs:
        return None
    ivs = {d[1] for d in derivs}
    if len(ivs) != 1:
        return None
    iv = ivs.pop()
    t0: float | None = None
    initial: dict[str, float] = {}
    for m in _INIT.finditer(t):
        if m.group(1):
            initial[m.group(1)] = float(m.group(3))
            t0 = float(m.group(2)) if t0 is None else t0
        else:
            initial[m.group(4)] = float(m.group(5))
    span: tuple[float, float] | None = None
    for rx in _SPAN:
        hit = rx.search(t)
        if hit:
            span = (float(hit.group(1)), float(hit.group(2)))
            break
    if span is None:
        until = _UNTIL.search(t)
        if until:
            span = (t0 or 0.0, float(until.group(1)))
    states = [d[0] for d in derivs]
    if span is None or any(s not in initial for s in states):
        return None
    taken = {iv, *states}
    for s in states:
        taken.add(f"{s}0")
    params = {}
    stripped = _DERIV.sub(" ", t)
    stripped = _INIT.sub(" ", stripped)
    for m in _ASSIGN.finditer(stripped):
        name = m.group(1)
        if name not in taken:
            params[name] = float(m.group(2))
    raw = {
        "name": f"simulation of {', '.join(states)}"[:80],
        "independent_variable": iv,
        "states": [{"name": s, "initial": initial[s]} for s in states],
        "equations": {s: e for s, _, e in derivs},
        "parameters": [{"name": k, "value": v} for k, v in params.items()],
        "t_span": [span[0], span[1]],
    }
    try:
        spec = SimulationSpec.model_validate(raw)
    except ValidationError:
        return None
    return Interpretation(
        tool_id=OPERATION,
        arguments=spec.model_dump(mode="json"),
        language="ar" if _ARABIC.search(text) else "en",
        rule="ode_initial_value",
        notes=("every derivative, initial value, parameter and the span were stated explicitly",),
    )
