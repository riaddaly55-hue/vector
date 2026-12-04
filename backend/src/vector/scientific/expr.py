"""A small, safe mathematical expression language.

Expressions arrive as text written by a user or proposed by a model. They are data: they are
tokenised and parsed here into a validated tree of whitelisted node types, and nothing else.
Python's ``eval``/``exec``, SymPy's ``sympify``/``parse_expr`` (which call ``eval``) and
``lambdify`` (which calls ``exec``) are never used on them. Symbolic objects are built from the
validated tree with SymPy constructors (``vector.scientific.symbolic``) and numerical functions
are compiled from it into closures over the ``math`` module (``compile_numeric`` below).

Grammar (precedence from low to high)::

    equation := expr '=' expr
    expr     := term (('+' | '-') term)*
    term     := unary (('*' | '/') unary | <implicit multiplication> unary)*
    unary    := ('+' | '-') unary | power
    power    := primary ('^' unary)?          # right-associative; '**' is accepted as '^'
    primary  := number | name | name '(' args ')' | '(' expr ')' | '√' primary

Implicit multiplication is accepted between adjacent operands ("2x", "2(x+1)", "(a)(b)",
"x y") and is recorded in the parse notes. A known function always needs parentheses; a name
written directly before "(" that is not a known function is rejected as an unknown function.

Arabic and other Unicode input is normalised first: Arabic-Indic and Eastern Arabic-Indic
digits, the Arabic decimal separator and comma, ×, ÷, ·, the Unicode minus, superscript powers,
π, √ and ∞. Anything outside the resulting ASCII alphabet is rejected with its position.
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from vector.scientific.errors import ComputeError
from vector.scientific.limits import STANDARD, ComputeLimits

# name -> (min args, max args). The only callable names in the language.
FUNCTIONS: dict[str, tuple[int, int]] = {
    "sin": (1, 1),
    "cos": (1, 1),
    "tan": (1, 1),
    "cot": (1, 1),
    "sec": (1, 1),
    "csc": (1, 1),
    "asin": (1, 1),
    "acos": (1, 1),
    "atan": (1, 1),
    "atan2": (2, 2),
    "sinh": (1, 1),
    "cosh": (1, 1),
    "tanh": (1, 1),
    "asinh": (1, 1),
    "acosh": (1, 1),
    "atanh": (1, 1),
    "exp": (1, 1),
    "log": (1, 2),  # natural log; log(x, b) is the base-b logarithm
    "ln": (1, 1),
    "log10": (1, 1),
    "log2": (1, 1),
    "sqrt": (1, 1),
    "cbrt": (1, 1),
    "abs": (1, 1),
    "sign": (1, 1),
    "floor": (1, 1),
    "ceiling": (1, 1),
    "factorial": (1, 1),
    "gamma": (1, 1),
    "erf": (1, 1),
    "min": (2, 10),
    "max": (2, 10),
}
ALIASES = {"arcsin": "asin", "arccos": "acos", "arctan": "atan", "ceil": "ceiling", "fabs": "abs"}
CONSTANTS = {"pi", "e", "oo"}  # π, Euler's number, infinity (limits and integral bounds)
CONSTANT_ALIASES = {"inf": "oo", "infinity": "oo", "Infinity": "oo"}  # "E" stays a variable
MAX_NAME = 24

_SUPERSCRIPTS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺", "0123456789-+")
_SUP_RUN = re.compile("[⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺]+")
_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_SYMBOLS = {
    "×": "*",
    "·": "*",
    "⋅": "*",
    "∙": "*",
    "÷": "/",
    "∕": "/",
    "−": "-",
    "–": "-",
    "—": "-",
    "٫": ".",
    "٬": "",
    "،": ",",
    "π": "pi",
    "∞": "oo",
    "√": "√",  # kept: handled by the tokenizer as a prefix square root
}
_ALLOWED = re.compile(r"[A-Za-z0-9_.+\-*/^(),=√\s]")
_TOKEN = re.compile(
    r"\s*(?:(?P<num>(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)|(?P<name>[A-Za-z][A-Za-z0-9_]*)"
    r"|(?P<op>\*\*|[+\-*/^(),=√]))"
)


@dataclass(frozen=True)
class Num:
    text: str  # exact decimal text, e.g. "2", "0.1", "1.5e-3"

    @property
    def is_integer(self) -> bool:
        return re.fullmatch(r"\d+", self.text) is not None


@dataclass(frozen=True)
class Name:
    id: str


@dataclass(frozen=True)
class Const:
    name: str  # one of CONSTANTS


@dataclass(frozen=True)
class Neg:
    arg: Node


@dataclass(frozen=True)
class Bin:
    op: str  # + - * / ^
    left: Node
    right: Node


@dataclass(frozen=True)
class Call:
    fn: str  # a FUNCTIONS key
    args: tuple[Node, ...]


Node = Num | Name | Const | Neg | Bin | Call


@dataclass
class Parsed:
    """A validated expression tree with the normalisation that produced it."""

    tree: Node
    original: str
    normalised: str  # the input after Unicode normalisation (what was tokenised)
    canonical: str  # the tree rendered back as text (the normalised representation)
    variables: tuple[str, ...]
    notes: list[str] = field(default_factory=list)
    nodes: int = 0


def normalise_text(text: str) -> tuple[str, list[str]]:
    """Map supported Unicode notation (Arabic digits and separators, ×, ÷, superscripts...)
    to the ASCII language. Returns the text and notes describing what was changed."""
    notes: list[str] = []
    out = _SUP_RUN.sub(lambda m: "^(" + m.group(0).translate(_SUPERSCRIPTS) + ")", text)
    if out != text:
        notes.append("superscript powers read as ^")
    t2 = out.translate(_ARABIC_DIGITS)
    if t2 != out:
        notes.append("Arabic-Indic digits read as 0-9")
    out = t2
    changed = False
    for k, v in _SYMBOLS.items():
        if k in out and k != v:
            out, changed = out.replace(k, v), True
    if changed:
        notes.append("mathematical symbols normalised (×, ÷, −, π, ∞, Arabic separators)")
    out = unicodedata.normalize("NFKC", out)
    return out, notes


def _reject(message: str, **detail: Any) -> ComputeError:
    return ComputeError("invalid_expression", message, **detail)


def _limit(message: str, **detail: Any) -> ComputeError:
    return ComputeError("limit_exceeded", message, **detail)


def tokenize(text: str) -> list[tuple[str, str, int]]:
    for i, ch in enumerate(text):
        if not _ALLOWED.fullmatch(ch):
            raise _reject(f"unsupported character {ch!r} at position {i}", position=i)
    tokens: list[tuple[str, str, int]] = []
    pos = 0
    while pos < len(text):
        if text[pos:].strip() == "":
            break
        m = _TOKEN.match(text, pos)
        if m is None or m.end() == pos:  # pragma: no cover - every allowed char tokenises
            raise _reject(f"cannot read the expression at position {pos}", position=pos)
        kind = m.lastgroup or "op"
        value = m.group(kind)
        tokens.append((kind, "^" if value == "**" else value, m.start(kind)))
        pos = m.end()
    return tokens


class _Parser:
    def __init__(self, tokens: list[tuple[str, str, int]], limits: ComputeLimits) -> None:
        self.toks = tokens
        self.i = 0
        self.limits = limits
        self.depth = 0
        self.nodes = 0
        self.notes: list[str] = []

    # -- helpers
    def peek(self) -> tuple[str, str, int] | None:
        return self.toks[self.i] if self.i < len(self.toks) else None

    def take(self) -> tuple[str, str, int]:
        tok = self.peek()
        if tok is None:
            raise _reject("the expression ends unexpectedly")
        self.i += 1
        return tok

    def expect(self, value: str) -> None:
        tok = self.peek()
        if tok is None or tok[1] != value:
            where = f"at position {tok[2]}" if tok else "at the end"
            raise _reject(f"expected {value!r} {where}")
        self.i += 1

    def node(self, n: Node) -> Node:
        self.nodes += 1
        if self.nodes > self.limits.max_nodes:
            raise _limit(f"the expression has more than {self.limits.max_nodes} nodes")
        return n

    def enter(self) -> None:
        self.depth += 1
        if self.depth > self.limits.max_depth:
            raise _limit(f"the expression is nested deeper than {self.limits.max_depth} levels")

    def starts_operand(self, tok: tuple[str, str, int] | None) -> bool:
        return tok is not None and (tok[0] in ("num", "name") or tok[1] in ("(", "√"))

    # -- grammar
    def expr(self) -> Node:
        self.enter()
        left = self.term()
        while (tok := self.peek()) is not None and tok[1] in ("+", "-"):
            self.i += 1
            left = self.node(Bin(tok[1], left, self.term()))
        self.depth -= 1
        return left

    def term(self) -> Node:
        left = self.unary()
        while True:
            tok = self.peek()
            if tok is not None and tok[1] in ("*", "/"):
                self.i += 1
                left = self.node(Bin(tok[1], left, self.unary()))
            elif self.starts_operand(tok):
                if "implicit multiplication" not in self.notes:
                    self.notes.append("implicit multiplication")
                left = self.node(Bin("*", left, self.unary()))
            else:
                return left

    def unary(self) -> Node:
        tok = self.peek()
        if tok is not None and tok[1] in ("+", "-"):
            self.i += 1
            self.enter()
            arg = self.unary()
            self.depth -= 1
            return arg if tok[1] == "+" else self.node(Neg(arg))
        return self.power()

    def power(self) -> Node:
        base = self.primary()
        tok = self.peek()
        if tok is not None and tok[1] == "^":
            self.i += 1
            self.enter()
            exponent = self.unary()
            self.depth -= 1
            self._check_power(base, exponent)
            return self.node(Bin("^", base, exponent))
        return base

    def primary(self) -> Node:
        kind, value, pos = self.take()
        if kind == "num":
            return self.node(self._number(value, pos))
        if value == "(":
            inner = self.expr()
            self.expect(")")
            return inner
        if value == "√":
            self.enter()
            arg = self.power()
            self.depth -= 1
            return self.node(Call("sqrt", (arg,)))
        if kind == "name":
            return self._name(value, pos)
        raise _reject(f"unexpected {value!r} at position {pos}", position=pos)

    def _number(self, text: str, pos: int) -> Num:
        try:
            d = Decimal(text)
        except InvalidOperation as exc:  # pragma: no cover - the regex admits only numbers
            raise _reject(f"invalid number {text!r}", position=pos) from exc
        mantissa = text.lower().split("e")[0].replace(".", "").lstrip("0")
        if len(mantissa) > self.limits.max_integer_digits:
            raise _limit(
                f"number at position {pos} has more than {self.limits.max_integer_digits} digits"
            )
        exp = d.adjusted()
        if abs(exp) > 300:
            raise _limit(f"number at position {pos} is outside 1e-300 .. 1e300")
        return Num(text)

    def _name(self, raw: str, pos: int) -> Node:
        if len(raw) > MAX_NAME:
            raise _reject(f"name at position {pos} is longer than {MAX_NAME} characters")
        name = ALIASES.get(raw, raw)
        tok = self.peek()
        if name in FUNCTIONS:
            if tok is None or tok[1] != "(":
                raise _reject(f"function {raw!r} at position {pos} needs parentheses")
            self.i += 1
            args: list[Node] = []
            self.enter()
            if (nxt := self.peek()) is not None and nxt[1] == ")":
                pass
            else:
                args.append(self.expr())
                while (nxt := self.peek()) is not None and nxt[1] == ",":
                    self.i += 1
                    args.append(self.expr())
            self.expect(")")
            self.depth -= 1
            lo, hi = FUNCTIONS[name]
            if not lo <= len(args) <= hi:
                raise _reject(
                    f"{raw} takes {lo if lo == hi else f'{lo}-{hi}'} argument(s), got {len(args)}"
                )
            if name == "ln":
                name = "log"
            return self.node(Call(name, tuple(args)))
        const = CONSTANT_ALIASES.get(raw, raw)
        if const in CONSTANTS:
            return self.node(Const(const))
        if tok is not None and tok[1] == "(" and tok[2] == pos + len(raw):
            raise _reject(
                f"unknown function {raw!r} at position {pos} (write {raw}*(...) to multiply)",
                position=pos,
            )
        return self.node(Name(raw))

    def _check_power(self, base: Node, exponent: Node) -> None:
        value = constant_value(exponent)
        if value is None:
            return
        if math.isnan(value) or abs(value) > self.limits.max_exponent:
            raise _limit(f"exponent exceeds the limit of {self.limits.max_exponent}")
        b = constant_value(base)
        if b is not None and b not in (0.0,) and math.isfinite(b):
            digits = abs(value) * math.log10(abs(b)) if abs(b) > 0 else 0
            if digits > 4000:
                raise _limit("a constant power would have more than 4000 digits")


def constant_value(node: Node) -> float | None:
    """The float value of a subtree without variables (None if it has any). Bounded: it
    never raises, returning inf or nan for overflow and domain errors."""
    try:
        f = compile_numeric(node, ())
        return f(())
    except ComputeError:
        return None
    except (OverflowError, ZeroDivisionError):
        return math.inf
    except (ValueError, TypeError):
        return math.nan


def _variables(node: Node, out: dict[str, None]) -> None:
    if isinstance(node, Name):
        out.setdefault(node.id)
    elif isinstance(node, Neg):
        _variables(node.arg, out)
    elif isinstance(node, Bin):
        _variables(node.left, out)
        _variables(node.right, out)
    elif isinstance(node, Call):
        for a in node.args:
            _variables(a, out)


_PREC = {"+": 1, "-": 1, "*": 2, "/": 2, "^": 4}


def render(node: Node, parent: int = 0, right: bool = False) -> str:
    """Canonical text of a tree: explicit operators, minimal parentheses."""
    if isinstance(node, Num):
        return node.text
    if isinstance(node, Name):
        return node.id
    if isinstance(node, Const):
        return node.name
    if isinstance(node, Call):
        return f"{node.fn}({', '.join(render(a) for a in node.args)})"
    if isinstance(node, Neg):
        s = "-" + render(node.arg, 3)
        return f"({s})" if parent >= 2 else s
    p = _PREC[node.op]
    if node.op == "^":
        s = f"{render(node.left, 5)}^{render(node.right, 3)}"
    else:
        s = f"{render(node.left, p)} {node.op} {render(node.right, p, right=True)}"
    tight = (
        p < parent
        or (p == parent and right and node.op in "-/")
        or (p == parent and node.op == "^")
    )
    return f"({s})" if tight else s


def parse(text: str, limits: ComputeLimits = STANDARD, *, allow: Sequence[str] = ()) -> Parsed:
    """Parse one expression. ``allow`` optionally restricts the variable names."""
    if not isinstance(text, str):
        raise _reject("an expression must be text")
    if len(text) > limits.max_expression_chars:
        raise _limit(f"the expression is longer than {limits.max_expression_chars} characters")
    normalised, notes = normalise_text(text)
    if not normalised.strip():
        raise _reject("the expression is empty")
    tokens = tokenize(normalised)
    if any(t[1] == "=" for t in tokens):
        raise _reject("'=' is not allowed in an expression (use an equation field)")
    p = _Parser(tokens, limits)
    tree = p.expr()
    if p.peek() is not None:
        tok = p.peek()
        assert tok is not None
        raise _reject(f"unexpected {tok[1]!r} at position {tok[2]}", position=tok[2])
    names: dict[str, None] = {}
    _variables(tree, names)
    variables = tuple(sorted(names))
    if len(variables) > limits.max_variables:
        raise _limit(f"more than {limits.max_variables} variables")
    if allow:
        extra = [v for v in variables if v not in allow]
        if extra:
            raise _reject(f"unknown variable(s): {', '.join(extra)}", unknown=extra)
    return Parsed(
        tree=tree,
        original=text,
        normalised=normalised,
        canonical=render(tree),
        variables=variables,
        notes=notes + p.notes,
        nodes=p.nodes,
    )


def parse_equation(text: str, limits: ComputeLimits = STANDARD) -> tuple[Parsed, Parsed]:
    """``lhs = rhs`` (a single '='; '==' is accepted). Without '=' the text is ``expr = 0``."""
    if not isinstance(text, str):
        raise _reject("an equation must be text")
    if len(text) > limits.max_expression_chars:
        raise _limit(f"the equation is longer than {limits.max_expression_chars} characters")
    normalised, _ = normalise_text(text)
    parts = re.split(r"==|=", normalised)
    if len(parts) > 2:
        raise _reject("an equation must contain exactly one '='")
    if len(parts) == 1:
        return parse(normalised, limits), parse("0", limits)
    return parse(parts[0], limits), parse(parts[1], limits)


def name_ok(name: str) -> bool:
    return (
        isinstance(name, str)
        and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,23}", name) is not None
        and ALIASES.get(name, name) not in FUNCTIONS
        and CONSTANT_ALIASES.get(name, name) not in CONSTANTS
    )


def check_name(name: str) -> str:
    if not name_ok(name):
        raise _reject(f"{name!r} is not a valid variable name")
    return name


# ---- numerical compilation (no exec, no lambdify) -------------------------------------------

NumFn = Callable[[Sequence[float]], float]


def _sign(x: float) -> float:
    return float((x > 0) - (x < 0))


def _cot(x: float) -> float:
    return 1.0 / math.tan(x)


def _sec(x: float) -> float:
    return 1.0 / math.cos(x)


def _csc(x: float) -> float:
    return 1.0 / math.sin(x)


def _log(x: float, b: float | None = None) -> float:
    return math.log(x) if b is None else math.log(x, b)


def _factorial(x: float) -> float:
    if x != int(x) or x < 0:
        raise ValueError("factorial needs a non-negative integer")
    if x > 170:
        raise OverflowError("factorial overflows a float")
    return float(math.factorial(int(x)))


MATH: dict[str, Callable[..., float]] = {
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "cot": _cot,
    "sec": _sec,
    "csc": _csc,
    "asin": math.asin,
    "acos": math.acos,
    "atan": math.atan,
    "atan2": math.atan2,
    "sinh": math.sinh,
    "cosh": math.cosh,
    "tanh": math.tanh,
    "asinh": math.asinh,
    "acosh": math.acosh,
    "atanh": math.atanh,
    "exp": math.exp,
    "log": _log,
    "log10": math.log10,
    "log2": math.log2,
    "sqrt": math.sqrt,
    "cbrt": math.cbrt,
    "abs": abs,
    "sign": _sign,
    "floor": lambda x: float(math.floor(x)),
    "ceiling": lambda x: float(math.ceil(x)),
    "factorial": _factorial,
    "gamma": math.gamma,
    "erf": math.erf,
    "min": min,
    "max": max,
}
CONST_VALUES = {"pi": math.pi, "e": math.e, "oo": math.inf}


def _pow(a: float, b: float) -> float:
    r = a**b
    if isinstance(r, complex):
        raise ValueError("a negative number raised to a fractional power is not real")
    return float(r)


def compile_numeric(node: Node, variables: Sequence[str]) -> NumFn:
    """Compile a tree into a real-valued function of ``variables`` (positional floats).

    Raises ``invalid_expression`` for a variable not in ``variables``. At call time domain
    errors surface as ``ValueError``, overflow as ``OverflowError`` and division by zero as
    ``ZeroDivisionError`` for the caller to report."""
    index = {v: i for i, v in enumerate(variables)}

    def build(n: Node) -> NumFn:
        if isinstance(n, Num):
            value = float(Decimal(n.text))
            return lambda _x: value
        if isinstance(n, Const):
            cv = CONST_VALUES[n.name]
            return lambda _x: cv
        if isinstance(n, Name):
            if n.id not in index:
                raise _reject(f"variable {n.id!r} has no value", variable=n.id)
            k = index[n.id]
            return lambda x: float(x[k])
        if isinstance(n, Neg):
            f = build(n.arg)
            return lambda x: -f(x)
        if isinstance(n, Call):
            fn = MATH[n.fn]
            args = [build(a) for a in n.args]
            if len(args) == 1:
                a0 = args[0]
                return lambda x: float(fn(a0(x)))
            return lambda x: float(fn(*(a(x) for a in args)))
        left, right = build(n.left), build(n.right)
        if n.op == "+":
            return lambda x: left(x) + right(x)
        if n.op == "-":
            return lambda x: left(x) - right(x)
        if n.op == "*":
            return lambda x: left(x) * right(x)
        if n.op == "/":
            return lambda x: left(x) / right(x)
        return lambda x: _pow(left(x), right(x))

    return build(node)
