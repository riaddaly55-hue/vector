"""Mathematical expressions: kept verbatim, and simple arithmetic checked exactly.

``evaluate`` accepts only numbers, + - * / ^ ** × ÷, unary minus and parentheses, with size
limits, and computes with ``fractions.Fraction`` (no floating-point drift, no ``eval``).
It is a check for stated arithmetic, not a computer-algebra system: symbolic algebra,
calculus and proofs are not verified.
"""

from __future__ import annotations

import ast
import re
from fractions import Fraction

from vector.reasoning.text import normalize

_OPS = "=+*/^×÷≤≥≠√∑∫π<>"
_EXPR = re.compile(
    r"\$[^$\n]{1,200}\$"  # inline LaTeX kept as written
    r"|(?:[A-Za-z0-9.()\[\]]+\s*[=+\-*/^×÷≤≥≠<>]\s*)+[A-Za-z0-9.()\[\]√π]+"
)
_CLAIM = re.compile(
    r"(?<![\w.])([0-9][0-9.\s()+\-*/^×÷]*[+\-*/^×÷][0-9.\s()+\-*/^×÷]*[0-9)])\s*=\s*(-?[0-9]+(?:\.[0-9]+)?)(?!\w|\.\d)"
)
MAX_LEN = 120
MAX_POW = 64


def expressions(text: str) -> list[str]:
    """Math-looking spans of the original text (verbatim), e.g. ``x^2 + 3x = 10``."""
    norm = normalize(text)
    out: list[str] = []
    for m in _EXPR.finditer(norm):
        span = text[m.start() : m.end()].strip().rstrip(".")
        has_op = any(ch in span for ch in _OPS) or re.search(r"\d\s*-\s*\d", span)
        if has_op and re.search(r"[0-9A-Za-z]", span) and span not in out:
            out.append(span)
    return out[:20]


class NotArithmetic(ValueError):
    pass


def evaluate(expr: str) -> Fraction:
    expr = normalize(expr).replace("×", "*").replace("÷", "/").replace("^", "**").strip()
    if len(expr) > MAX_LEN or not re.fullmatch(r"[0-9.\s()+\-*/]+", expr):
        raise NotArithmetic(expr)
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as exc:
        raise NotArithmetic(expr) from exc
    return _eval(tree.body)


def _eval(node: ast.expr) -> Fraction:
    if isinstance(node, ast.Constant) and isinstance(node.value, int | float):
        return Fraction(str(node.value))
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub | ast.UAdd):
        v = _eval(node.operand)
        return -v if isinstance(node.op, ast.USub) else v
    if isinstance(node, ast.BinOp):
        a, b = _eval(node.left), _eval(node.right)
        if isinstance(node.op, ast.Add):
            return a + b
        if isinstance(node.op, ast.Sub):
            return a - b
        if isinstance(node.op, ast.Mult):
            return a * b
        if isinstance(node.op, ast.Div):
            if b == 0:
                raise NotArithmetic("division by zero")
            return a / b
        if isinstance(node.op, ast.Pow):
            if b.denominator != 1 or abs(b) > MAX_POW:
                raise NotArithmetic("unsupported power")
            return a ** int(b)
    raise NotArithmetic(type(node).__name__)


def check_claims(text: str) -> list[tuple[str, str, bool, str]]:
    """Every ``<arithmetic> = <number>`` claim: (expression, stated, correct, computed)."""
    out = []
    for m in _CLAIM.finditer(normalize(text)):
        expr, stated = m.group(1).strip(), m.group(2)
        try:
            value = evaluate(expr)
        except NotArithmetic:
            continue
        ok = value == Fraction(stated)
        shown = str(value.numerator) if value.denominator == 1 else f"{float(value):.6g}"
        if not ok and value.denominator != 1:
            # a rounded decimal is accepted to the precision it was written with
            places = len(stated.split(".")[1]) if "." in stated else 0
            ok = round(float(value), places) == float(stated)
        out.append((expr, stated, ok, shown))
    return out
