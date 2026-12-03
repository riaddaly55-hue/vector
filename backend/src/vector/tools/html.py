"""Bounded HTML to text/structure extraction with the standard library parser."""

from __future__ import annotations

import re
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

_SKIP = {"script", "style", "noscript", "template", "svg", "iframe", "object", "head"}
_BLOCK = {
    "p",
    "div",
    "br",
    "li",
    "tr",
    "section",
    "article",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "pre",
    "blockquote",
    "table",
    "ul",
    "ol",
}


class _Parser(HTMLParser):
    def __init__(self, base: str, max_links: int) -> None:
        super().__init__(convert_charrefs=True)
        self.base, self.max_links = base, max_links
        self.skip = 0
        self.title = ""
        self.in_title = False
        self.heading: str | None = None
        self.headings: list[dict[str, str]] = []
        self.links: list[dict[str, str]] = []
        self.link: dict[str, str] | None = None
        self.description = ""
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: v or "" for k, v in attrs}
        if tag == "title":
            self.in_title = True
        if tag == "meta" and a.get("name", "").lower() == "description":
            self.description = a.get("content", "")[:500]
        if tag in _SKIP and tag != "head":
            self.skip += 1
        if tag in _BLOCK:
            self.parts.append("\n")
        if re.fullmatch(r"h[1-6]", tag):
            self.heading = tag
            self.headings.append({"level": tag, "text": ""})
        if tag == "a" and len(self.links) < self.max_links:
            href = urljoin(self.base, a.get("href", ""))
            if urlsplit(href).scheme in ("http", "https"):
                self.link = {"url": href[:2048], "text": ""}

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self.in_title = False
        if tag in _SKIP and tag != "head" and self.skip:
            self.skip -= 1
        if self.heading == tag:
            self.heading = None
        if tag == "a" and self.link is not None:
            self.link["text"] = self.link["text"].strip()[:200]
            self.links.append(self.link)
            self.link = None
        if tag in _BLOCK:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.title += data
            return
        if self.skip:
            return
        self.parts.append(data)
        if self.heading is not None and self.headings:
            self.headings[-1]["text"] += data
        if self.link is not None:
            self.link["text"] += data


def parse_html(html: str, base: str, *, max_links: int = 200) -> dict[str, object]:
    p = _Parser(base, max_links)
    try:
        p.feed(html)
        p.close()
    except Exception:  # noqa: S110 - malformed markup: keep what was parsed
        pass
    text = re.sub(r"[ \t\r\f\v]+", " ", "".join(p.parts))
    text = re.sub(r"\n\s*\n+", "\n\n", text).strip()
    return {
        "title": re.sub(r"\s+", " ", p.title).strip()[:300],
        "description": p.description,
        "headings": [
            {"level": h["level"], "text": re.sub(r"\s+", " ", h["text"]).strip()[:300]}
            for h in p.headings
            if h["text"].strip()
        ][:100],
        "links": p.links,
        "text": text,
    }
