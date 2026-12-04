"""TypeScript and JavaScript: *partial* parsing.

A lexical tokenizer that understands strings, template literals (with nested ``${}``), line
and block comments, regular-expression literals and JSX text/attributes in ``.tsx``/``.jsx``
files. On the tokens it extracts declaration-level structure (imports, exports, functions,
arrow functions bound to names, classes, interfaces, types, enums), tests, express-style
routes and bracket balance. It is not a full grammar and performs no type checking, so its
results are labelled ``partially_parsed``.

| rule | finding |
|---|---|
| SC001 | unbalanced bracket (syntax) |
| SC002 | unterminated string, template, comment or regex (syntax) |
| JS100 | loose equality ``==`` / ``!=`` (except ``== null``) |
| JS101 | ``debugger`` statement |
| JS102 | ``eval`` / ``new Function`` |
| JS103 | ``console.log`` in non-test source |
| JS104 | ``var`` declaration |
| JS105 | empty ``catch`` block |
| TS100 | explicit ``any`` |
| TS101 | ``@ts-ignore`` / ``@ts-nocheck`` |
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from vector.programming.model import Import, Issue, Loc, Route, Symbol
from vector.programming.secrets import clean

Tok = tuple[str, str, int]  # kind, value, line
_ID_START = re.compile(r"[A-Za-z_$À-￿]")
_ID = re.compile(r"[A-Za-z0-9_$À-￿]*")
_NUM = re.compile(r"(?:0[xXoObB][0-9a-fA-F_]+|\d[\d_]*(?:\.\d*)?(?:[eE][+-]?\d+)?|\.\d+)n?")
_PUNCT = sorted(
    [
        "===",
        "!==",
        "...",
        "**=",
        "<<=",
        ">>=",
        ">>>",
        "??",
        "?.",
        "=>",
        "==",
        "!=",
        "<=",
        ">=",
        "&&",
        "||",
        "++",
        "--",
        "+=",
        "-=",
        "*=",
        "/=",
        "%=",
        "&=",
        "|=",
        "^=",
        "**",
        "<<",
        ">>",
        "{",
        "}",
        "(",
        ")",
        "[",
        "]",
        ";",
        ",",
        "<",
        ">",
        "+",
        "-",
        "*",
        "/",
        "%",
        "&",
        "|",
        "^",
        "!",
        "~",
        "?",
        ":",
        "=",
        ".",
        "@",
        "#",
    ],
    key=len,
    reverse=True,
)
_MASTER = re.compile(
    r"(?P<ws>[ \t\r\n\ufeff]+)|(?P<lc>//[^\n]*)|(?P<bc>/\*)"
    r"|(?P<id>[A-Za-z_$\u00c0-\uffff][A-Za-z0-9_$\u00c0-\uffff]*)"
    r"|(?P<num>(?:0[xXoObB][0-9a-fA-F_]+|\d[\d_]*(?:\.\d*)?(?:[eE][+-]?\d+)?|\.\d+)n?)"
)
_PUNCT_RE = re.compile("|".join(re.escape(p) for p in _PUNCT))
_WS = re.compile(r"[ \t\r\n\ufeff]+")
_REGEX_AFTER_KW = frozenset(
    [
        "return",
        "typeof",
        "case",
        "do",
        "else",
        "in",
        "of",
        "new",
        "delete",
        "void",
        "throw",
        "yield",
        "await",
        "instanceof",
    ]
)
_REGEX_AFTER_PUNCT = frozenset(
    [
        "(",
        ",",
        "=",
        ":",
        "[",
        "!",
        "&",
        "|",
        "?",
        "{",
        "}",
        ";",
        "+",
        "-",
        "*",
        "%",
        "<",
        ">",
        "~",
        "^",
        "=>",
        "==",
        "!=",
        "===",
        "!==",
        "<=",
        ">=",
        "&&",
        "||",
        "??",
        "+=",
        "-=",
        "*=",
        "/=",
        "%=",
        "**",
    ]
)
_ROUTE = frozenset({"get", "post", "put", "patch", "delete", "all", "use"})
_BRANCH = frozenset({"if", "for", "while", "case", "catch", "&&", "||", "??", "?"})


@dataclass
class ScriptResult:
    ok: bool
    symbols: list[Symbol] = field(default_factory=list)
    imports: list[Import] = field(default_factory=list)
    routes: list[Route] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    tests: list[str] = field(default_factory=list)
    comments: list[tuple[str, int]] = field(default_factory=list)
    tokens: int = 0


class _Lexer:
    def __init__(self, text: str, path: str, jsx: bool) -> None:
        self.s, self.path, self.jsx = text, path, jsx
        self.i, self.line = 0, 1
        self.toks: list[Tok] = []
        self.comments: list[tuple[str, int]] = []
        self.errors: list[tuple[str, int]] = []
        # mode stack: ("js", brace_depth) | ("tpl", 0) | ("jsx_text", 0) | ("jsx_tag", closing)
        self.modes: list[list[object]] = [["js", 0]]

    def _adv(self, n: int) -> None:
        self.line += self.s.count("\n", self.i, self.i + n)
        self.i += n

    def _regex_ok(self) -> bool:
        if not self.toks:
            return True
        kind, val, _ = self.toks[-1]
        if kind in ("jsx", "open"):  # start of an element, a JSX {expression} or a ${}
            return True
        if kind == "close":  # a completed JSX element is an operand
            return False
        if kind == "punct" and val == "!" and len(self.toks) > 1:
            k2, v2, _ = self.toks[-2]
            if (
                k2 in ("number", "string", "template", "regex", "close")
                or (k2 == "ident" and v2 not in _REGEX_AFTER_KW)
                or v2 in (")", "]")
            ):
                return False  # TypeScript non-null assertion: `x! / y`
        if kind == "punct":
            return val in _REGEX_AFTER_PUNCT
        return kind == "ident" and val in _REGEX_AFTER_KW

    def _string(self, q: str) -> None:
        start = self.line
        j = self.i + 1
        while j < len(self.s):
            c = self.s[j]
            if c == "\\":
                j += 2
                continue
            if c == q:
                self.toks.append(("string", self.s[self.i + 1 : j], start))
                self._adv(j + 1 - self.i)
                return
            if c == "\n":
                break
            j += 1
        self.errors.append(("unterminated string literal", start))
        self._adv(max(1, j - self.i))

    def _template(self) -> None:
        """Scan template text from just after a backtick or a closing ``}`` of ``${``."""
        start = self.line
        j = self.i
        while j < len(self.s):
            c = self.s[j]
            if c == "\\":
                j += 2
                continue
            if c == "`":
                self.toks.append(("template", self.s[self.i : j], start))
                self._adv(j + 1 - self.i)
                self.modes.pop()
                return
            if c == "$" and self.s.startswith("${", j):
                self.toks.append(("template", self.s[self.i : j], start))
                self._adv(j + 2 - self.i)
                self.modes.append(["js", 0])
                self.toks.append(("open", "${", self.line))
                return
            j += 1
        self.errors.append(("unterminated template literal", start))
        self._adv(len(self.s) - self.i)
        self.modes.pop()

    def _regex(self) -> None:
        start = self.line
        j, in_class = self.i + 1, False
        while j < len(self.s):
            c = self.s[j]
            if c == "\\":
                j += 2
                continue
            if c == "\n":
                break
            if c == "[":
                in_class = True
            elif c == "]":
                in_class = False
            elif c == "/" and not in_class:
                j += 1
                while j < len(self.s) and self.s[j].isalpha():
                    j += 1
                self.toks.append(("regex", self.s[self.i : j], start))
                self._adv(j - self.i)
                return
            j += 1
        self.errors.append(("unterminated regular expression", start))
        self._adv(max(1, j - self.i))

    def _jsx_start_ok(self) -> bool:
        if not self.jsx or not self._regex_ok():
            return False
        nxt = self.s[self.i + 1 : self.i + 2]
        return bool(nxt) and (nxt == ">" or bool(_ID_START.match(nxt)))

    def _element_done(self) -> None:
        if self.modes and self.modes[-1][0] == "js":
            self.toks.append(("close", ">", self.line))

    def run(self) -> None:
        s = self.s
        while self.i < len(s):
            mode = self.modes[-1]
            c = s[self.i]
            if mode[0] == "tpl":
                self._template()
                continue
            if mode[0] == "jsx_text":
                if c == "{":
                    self._adv(1)
                    self.modes.append(["js", 0])
                    self.toks.append(("open", "{", self.line))
                elif c == "<":
                    closing = s.startswith("</", self.i)
                    self._adv(2 if closing else 1)
                    self.modes.append(["jsx_tag", closing])
                else:
                    j = self.i
                    while j < len(s) and s[j] not in "{<":
                        j += 1
                    self._adv(max(1, j - self.i))
                continue
            if mode[0] == "jsx_tag":
                if c.isspace():
                    self._adv(1)
                elif c in "\"'":
                    self._string(c)
                elif c == "{":
                    self._adv(1)
                    self.modes.append(["js", 0])
                    self.toks.append(("open", "{", self.line))
                elif s.startswith("/>", self.i):
                    self._adv(2)
                    self.modes.pop()
                    self._element_done()
                elif c == ">":
                    self._adv(1)
                    was_closing = bool(mode[1])
                    self.modes.pop()
                    if was_closing:
                        if self.modes and self.modes[-1][0] == "jsx_text":
                            self.modes.pop()
                        self._element_done()
                    else:
                        self.modes.append(["jsx_text", 0])
                else:
                    self._adv(1)
                continue
            # js mode
            m = _MASTER.match(s, self.i)
            if m is not None:
                g, end = m.lastgroup, m.end()
                if g == "ws":
                    self._adv(end - self.i)
                elif g == "lc":
                    self.comments.append((m.group(0), self.line))
                    self.i = end
                elif g == "bc":
                    close = s.find("*/", self.i + 2)
                    if close < 0:
                        self.errors.append(("unterminated block comment", self.line))
                        close = len(s) - 2
                    self.comments.append((s[self.i : close + 2], self.line))
                    self._adv(close + 2 - self.i)
                elif g == "id":
                    self.toks.append(("ident", m.group(0), self.line))
                    self.i = end
                else:
                    self.toks.append(("number", m.group(0), self.line))
                    self.i = end
                continue
            if c in "\"'":
                self._string(c)
            elif c == "`":
                self._adv(1)
                self.modes.append(["tpl", 0])
            elif c == "/" and self._regex_ok():
                self._regex()
            elif c == "<" and self._jsx_start_ok():
                self._adv(1)
                self.modes.append(["jsx_tag", False])
                self.toks.append(("jsx", "<", self.line))
            else:
                pm = _PUNCT_RE.match(s, self.i)
                p = pm.group(0) if pm else c
                if p == "{":
                    mode[1] = int(mode[1]) + 1  # type: ignore[call-overload]
                elif p == "}":
                    if int(mode[1]) == 0 and len(self.modes) > 1:  # type: ignore[call-overload]
                        self._adv(1)
                        self.modes.pop()
                        continue
                    mode[1] = int(mode[1]) - 1  # type: ignore[call-overload]
                self.toks.append(("punct", p, self.line))
                self._adv(len(p))
        if len(self.modes) > 1 and self.modes[-1][0] != "js":
            self.errors.append(("unterminated JSX element or template", self.line))


def _balance(toks: list[Tok]) -> list[tuple[str, int]]:
    pairs = {")": "(", "]": "[", "}": "{"}
    stack: list[tuple[str, int]] = []
    errs: list[tuple[str, int]] = []
    for kind, v, line in toks:
        if kind != "punct":
            continue
        if v in "([{":
            stack.append((v, line))
        elif v in ")]}":
            if not stack or stack[-1][0] != pairs[v]:
                errs.append((f"unexpected '{v}'", line))
                if stack and v == "}" and "{" in [b for b, _ in stack]:
                    while stack and stack[-1][0] != "{":
                        stack.pop()
                    stack.pop()
                continue
            stack.pop()
    errs += [(f"'{b}' opened here is never closed", line) for b, line in stack[:5]]
    return errs


def _issue(
    path: str,
    lines: list[str],
    rule: str,
    sev: str,
    cat: str,
    msg: str,
    line: int,
    basis: str = "static_rule",
) -> Issue:
    snippet = clean(lines[line - 1].strip())[:200] if 0 < line <= len(lines) else ""
    return Issue(
        rule=rule,
        severity=sev,
        category=cat,
        message=msg,
        loc=Loc(path=path, line=line),
        snippet=snippet,
        basis=basis,
    )


def parse(path: str, text: str, *, typescript: bool, test: bool) -> ScriptResult:
    lines = text.splitlines()
    lx = _Lexer(text, path, jsx=path.endswith((".tsx", ".jsx")))
    lx.run()
    toks = lx.toks
    res = ScriptResult(ok=True, comments=lx.comments, tokens=len(toks))
    for msg, line in lx.errors:
        res.issues.append(_issue(path, lines, "SC002", "error", "syntax", msg, line, "parser"))
    for msg, line in _balance(toks)[:10]:
        res.issues.append(
            _issue(
                path,
                lines,
                "SC001",
                "error",
                "syntax",
                f"unbalanced bracket: {msg}",
                line,
                "parser",
            )
        )
    res.ok = not res.issues

    depth = 0
    n = len(toks)

    def val(k: int) -> str:
        return toks[k][1] if 0 <= k < n else ""

    def extent(k: int) -> tuple[int, int]:
        """(end index, end line) of the declaration starting at token k at depth 0."""
        d, entered = 0, False
        j = k
        while j < n:
            kind, v, line = toks[j]
            if kind == "punct":
                if v in "({[":
                    d += 1
                    entered = entered or v == "{"
                elif v in ")}]":
                    d -= 1
                    if d <= 0 and entered and v == "}":
                        return j, line
                elif v == ";" and d == 0:
                    return j, line
            j += 1
        return n - 1, toks[-1][2] if toks else 1

    def body_stats(a: int, b: int) -> tuple[list[str], int]:
        calls: list[str] = []
        cx = 1
        for j in range(a, min(b + 1, n)):
            kind, v, _ = toks[j]
            if v in _BRANCH and (kind == "ident" or kind == "punct"):
                cx += 1
            if (
                (
                    kind == "ident"
                    and val(j + 1) == "("
                    and v not in ("if", "for", "while", "switch", "catch", "function", "return")
                )
                and v not in calls
                and len(calls) < 60
            ):
                calls.append(v)
        return calls, cx

    k = 0
    while k < n:
        kind, v, line = toks[k]
        if kind == "punct":
            if v in "{":
                depth += 1
            elif v == "}":
                depth = max(0, depth - 1)
        if kind == "ident":
            prev = val(k - 1)
            # imports / re-exports
            if (
                v == "import"
                and prev != "."
                and val(k + 1) == "("
                and k + 2 < n
                and toks[k + 2][0] == "string"
            ):
                res.imports.append(Import(module=val(k + 2), names=[], line=line))
            elif v == "import" and depth == 0 and prev != ".":
                j, names = k + 1, []
                while j < n and toks[j][0] != "string" and val(j) != ";" and j - k < 200:
                    if toks[j][0] == "ident" and toks[j][1] not in ("from", "type", "as", "import"):
                        names.append(toks[j][1])
                    j += 1
                if j < n and toks[j][0] == "string":
                    res.imports.append(Import(module=toks[j][1], names=names[:40], line=line))
            elif v == "require" and val(k + 1) == "(" and k + 2 < n and toks[k + 2][0] == "string":
                res.imports.append(Import(module=toks[k + 2][1], names=[], line=line))
            elif v == "export" and depth == 0:
                j = k + 1
                while (
                    j < n
                    and val(j) not in (";",)
                    and j - k < 200
                    and not (
                        toks[j][0] == "ident"
                        and toks[j][1]
                        in (
                            "function",
                            "class",
                            "const",
                            "let",
                            "var",
                            "interface",
                            "type",
                            "enum",
                            "default",
                            "async",
                            "abstract",
                            "declare",
                        )
                    )
                ):
                    if val(j) == "from" and j + 1 < n and toks[j + 1][0] == "string":
                        res.imports.append(Import(module=toks[j + 1][1], names=[], line=line))
                        break
                    j += 1
            # declarations at top level
            if depth == 0 and v in (
                "function",
                "class",
                "interface",
                "type",
                "enum",
                "const",
                "let",
                "var",
            ):
                exported = "export" in (val(k - 1), val(k - 2), val(k - 3))
                name_tok = k + 1
                if v == "function" and val(name_tok) == "*":
                    name_tok += 1
                name = val(name_tok)
                if name_tok < n and toks[name_tok][0] == "ident":
                    if v == "type" and val(name_tok + 1) not in ("=", "<"):
                        k += 1
                        continue
                    end_i, end_line = extent(k)
                    calls, cx = body_stats(k, end_i)
                    if v in ("const", "let", "var"):
                        window = [val(j) for j in range(name_tok + 1, min(name_tok + 8, n))]
                        is_fn = "=" in window[:3] and any(
                            w in ("=>", "function")
                            for w in [
                                val(j) for j in range(name_tok, min(end_i + 1, name_tok + 40))
                            ]
                        )
                        skind = "function" if is_fn else "variable"
                    else:
                        skind = {
                            "function": "function",
                            "class": "class",
                            "interface": "interface",
                            "type": "type",
                            "enum": "enum",
                        }[v]
                        if v == "function" and val(k - 1) == "async":
                            skind = "async_function"
                    params: list[str] = []
                    if skind in ("function", "async_function"):
                        j = name_tok + 1
                        while j < n and val(j) != "(" and j - name_tok < 40:
                            j += 1
                        d2 = 0
                        while j < n:
                            if val(j) == "(":
                                d2 += 1
                            elif val(j) == ")":
                                d2 -= 1
                                if d2 == 0:
                                    break
                            elif (
                                d2 == 1
                                and toks[j][0] == "ident"
                                and val(j + 1) in (",", ")", ":", "=", "?")
                                and val(j - 1) in ("(", ",", "...")
                            ):
                                params.append(val(j))
                            j += 1
                    res.symbols.append(
                        Symbol(
                            name=name,
                            kind=skind,
                            qualname=name,
                            line=line,
                            end_line=end_line,
                            exported=exported,
                            params=params[:20],
                            calls=calls if skind != "variable" else [],
                            complexity=cx
                            if skind in ("function", "async_function", "class")
                            else None,
                        )
                    )
            # tests and routes
            if (
                v in ("it", "test")
                and val(k + 1) == "("
                and k + 2 < n
                and toks[k + 2][0] in ("string", "template")
            ):
                res.tests.append(toks[k + 2][1][:120])
            if (
                v in _ROUTE
                and prev == "."
                and val(k + 1) == "("
                and k + 2 < n
                and toks[k + 2][0] == "string"
                and toks[k + 2][1].startswith("/")
                and val(k - 2) in ("app", "router", "server", "api")
            ):
                res.routes.append(
                    Route(
                        method=v.upper(),
                        path=toks[k + 2][1][:200],
                        handler=f"{val(k - 2)}.{v}",
                        loc=Loc(path=path, line=line),
                        framework="express-style",
                    )
                )
            # rules
            if v == "debugger":
                res.issues.append(
                    _issue(path, lines, "JS101", "warning", "bug_risk", "debugger statement", line)
                )
            if v == "eval" and val(k + 1) == "(" and prev != ".":
                res.issues.append(
                    _issue(
                        path,
                        lines,
                        "JS102",
                        "warning",
                        "security",
                        "eval() executes dynamic code",
                        line,
                    )
                )
            if v == "Function" and prev == "new":
                res.issues.append(
                    _issue(
                        path,
                        lines,
                        "JS102",
                        "warning",
                        "security",
                        "new Function() executes dynamic code",
                        line,
                    )
                )
            if v == "console" and val(k + 1) == "." and val(k + 2) == "log" and not test:
                res.issues.append(
                    _issue(
                        path, lines, "JS103", "info", "quality", "console.log left in source", line
                    )
                )
            if v == "var" and prev not in (".",):
                res.issues.append(
                    _issue(
                        path,
                        lines,
                        "JS104",
                        "info",
                        "style",
                        "'var' is function-scoped; prefer let/const",
                        line,
                    )
                )
            if v == "catch":
                j = k + 1
                if val(j) == "(":
                    while j < n and val(j) != ")":
                        j += 1
                    j += 1
                if val(j) == "{" and val(j + 1) == "}":
                    res.issues.append(
                        _issue(
                            path,
                            lines,
                            "JS105",
                            "warning",
                            "bug_risk",
                            "empty catch block swallows the error",
                            line,
                        )
                    )
            if typescript and v == "any" and prev in (":", "as", "<", ",", "|", "("):
                res.issues.append(
                    _issue(
                        path,
                        lines,
                        "TS100",
                        "info",
                        "quality",
                        "explicit 'any' disables type checking here",
                        line,
                    )
                )
        elif kind == "punct" and v in ("==", "!=") and val(k + 1) not in ("null",):
            res.issues.append(
                _issue(
                    path,
                    lines,
                    "JS100",
                    "warning",
                    "bug_risk",
                    f"loose equality '{v}' coerces types; use '{v}='",
                    line,
                )
            )
        k += 1
    for c, line in res.comments:
        if "@ts-ignore" in c or "@ts-nocheck" in c:
            res.issues.append(
                _issue(
                    path,
                    lines,
                    "TS101",
                    "warning",
                    "quality",
                    "type checking suppressed by a comment",
                    line,
                )
            )
    res.issues.sort(key=lambda i: (i.loc.line or 0, i.rule))
    return res
