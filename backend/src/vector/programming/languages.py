"""Which language a file is, and how deeply V0 can understand it.

| language | level | how |
|---|---|---|
| Python | fully_parsed | ``ast`` (standard library) |
| JSON | fully_parsed | ``json`` with duplicate-key detection |
| YAML | fully_parsed | ``yaml.safe_load`` (PyYAML, a base dependency) |
| TOML | fully_parsed | ``tomllib`` (standard library) |
| TS / JS | partially_parsed | lexer + declarations (``scriptparse``); no grammar, no types |
| Markdown | partially_parsed | headings, links, code fences; not full CommonMark |
| other text (CSS, SQL, shell, INI...) | textually_inspected | lines only |
| binary, undecodable, too large | unsupported | not read |
"""

from __future__ import annotations

from pathlib import PurePosixPath

from vector.programming.model import ParseLevel, Role

LANGUAGE_BY_SUFFIX = {
    ".py": "python",
    ".pyi": "python",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".mts": "typescript",
    ".cts": "typescript",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".json": "json",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".toml": "toml",
    ".md": "markdown",
    ".markdown": "markdown",
}
TEXT_ONLY = frozenset(
    {
        ".css",
        ".scss",
        ".html",
        ".sql",
        ".sh",
        ".ini",
        ".cfg",
        ".txt",
        ".rst",
        ".xml",
        ".csv",
        ".lock",
        ".env.example",
        ".gitignore",
        ".dockerignore",
    }
)
LEVEL = {
    "python": "fully_parsed",
    "json": "fully_parsed",
    "yaml": "fully_parsed",
    "toml": "fully_parsed",
    "typescript": "partially_parsed",
    "javascript": "partially_parsed",
    "markdown": "partially_parsed",
    "text": "textually_inspected",
}
PARSER = {
    "python": "python-ast",
    "json": "json",
    "yaml": "pyyaml-safe",
    "toml": "tomllib",
    "typescript": "vector-script-lexer",
    "javascript": "vector-script-lexer",
    "markdown": "vector-markdown-outline",
    "text": "lines",
}
CONFIG_NAMES = frozenset(
    {
        "pyproject.toml",
        "package.json",
        "tsconfig.json",
        "setup.cfg",
        "setup.py",
        "tox.ini",
        "requirements.txt",
        "uv.lock",
        "pnpm-lock.yaml",
        "package-lock.json",
        "yarn.lock",
        "vite.config.ts",
        "vitest.config.ts",
        "eslint.config.js",
        ".eslintrc.json",
        "Makefile",
        "Dockerfile",
        "docker-compose.yml",
        "compose.yaml",
        ".pre-commit-config.yaml",
        "mypy.ini",
        "ruff.toml",
        ".prettierrc",
        "jest.config.js",
        "babel.config.js",
    }
)
NAMED = {"Dockerfile": "text", "Makefile": "text", "LICENSE": "text"}


def language(path: str) -> str | None:
    p = PurePosixPath(path)
    if p.name in NAMED:
        return NAMED[p.name]
    lang = LANGUAGE_BY_SUFFIX.get(p.suffix.lower())
    if lang:
        return lang
    if p.suffix.lower() in TEXT_ONLY or (p.name.startswith(".") and not p.suffix):
        return "text"
    return None


def level(lang: str | None) -> ParseLevel:
    if lang is None:
        return "unsupported"
    lv = LEVEL.get(lang, "textually_inspected")
    return lv  # type: ignore[return-value]


def is_test(path: str) -> bool:
    p = PurePosixPath(path)
    name = p.name
    parts = set(p.parts[:-1])
    return (
        (name.startswith("test_") and name.endswith(".py"))
        or name.endswith("_test.py")
        or name == "conftest.py"
        or any(s in name for s in (".test.", ".spec."))
        or (
            bool(parts & {"tests", "test", "__tests__"})
            and p.suffix in (".py", ".ts", ".tsx", ".js", ".jsx", ".mjs")
        )
    )


def role(path: str, lang: str | None) -> Role:
    p = PurePosixPath(path)
    if p.name in CONFIG_NAMES or p.name.startswith((".eslintrc", "tsconfig")):
        return "config" if p.name not in ("Dockerfile", "Makefile") else "build"
    if is_test(path):
        return "test"
    if lang in ("python", "typescript", "javascript"):
        return "source"
    if lang == "markdown" or (p.suffix.lower() in (".rst", ".txt") and "docs" in p.parts):
        return "docs"
    if lang in ("json", "yaml", "toml") or p.suffix.lower() in (".ini", ".cfg"):
        return "config" if not {"fixtures", "data"} & set(p.parts) else "data"
    if p.suffix.lower() in (".csv",):
        return "data"
    return "other"
