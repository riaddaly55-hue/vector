"""Research quality hardening (Day 12.6): relevance, metadata integrity, text normalisation and
excerpt quality. Fully offline: synthetic fixtures (labelled as test data) and a local mock
server. No result here says anything about the scientific quality of research output."""

from __future__ import annotations

import json
import threading
import zlib
from collections.abc import Iterator
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest

from tests.test_research import full_run, make, stage
from vector.persistence.models import ResearchDocumentRow, ResearchSourceRow
from vector.research import evidence as ev
from vector.research import normalize as nz
from vector.research import relevance as rel
from vector.research.acquisition import choose_title, filename_like
from vector.research.models import ResearchSpec
from vector.research.question import understand
from vector.research.report import reference
from vector.research.scope import scope as build_scope
from vector.research.scope import subquestions as build_subquestions
from vector.tools.scholarly import ScholarlyBackend, _openalex_type

FIXTURE = "SYNTHETIC TEST FIXTURE (not research data)."
QUESTION = "What is the effect of graphene anodes on lithium-ion battery capacity?"
NOW = datetime(2026, 1, 1, tzinfo=UTC)


def spec_for(question: str = QUESTION) -> ResearchSpec:
    s = understand(question)
    s = s.model_copy(update={"scope": build_scope(s)})
    return s.model_copy(update={"subquestions": build_subquestions(s)})


# ---- 1. relevance ---------------------------------------------------------------------------

RELEVANT = [
    (
        "A lithium-ion battery based on a graphene nanoflakes ink anode",
        "We report a lithium-ion battery with a graphene ink anode and its specific capacity.",
    ),
    (
        "Mn3O4-Graphene Hybrid as a High Capacity Anode Material for Lithium Ion Batteries",
        "Mn3O4 nanoparticles grown on graphene give a high specific capacity.",
    ),
]
NOT_RELEVANT = {
    # shared generic keywords only ("battery", "capacity", "lithium-ion")
    "thermal": (
        "Comprehensive Analysis of Thermal Dissipation in Lithium-Ion Battery Packs",
        "Cooling of lithium-ion battery packs under different airflow conditions.",
    ),
    "silicon": (
        "Capacity Fade due to Side-reactions in Silicon Anodes in Lithium-ion Batteries",
        "Side reactions cause capacity fade in silicon thin-film anodes.",
    ),
    "generic": ("Improving battery capacity and performance", "A review of battery capacity."),
    # similar scientific terminology
    "graphite": ("Graphite anodes for lithium-ion batteries", "Graphite anode capacity limits."),
    "supercap": ("Graphene oxide electrodes for supercapacitors", "Graphene oxide films."),
    "unrelated": ("Bread recipes", "Flour, water and yeast."),
}


@pytest.mark.parametrize(("title", "abstract"), RELEVANT)
def test_relevant_scholarly_results_are_directly_relevant(title: str, abstract: str) -> None:
    r = rel.score(spec_for(), title, abstract)
    assert r["class"] == "directly_relevant", r
    assert r["score"] >= 0.55


@pytest.mark.parametrize("key", sorted(NOT_RELEVANT))
def test_generic_keywords_and_similar_terms_never_qualify(key: str) -> None:
    title, abstract = NOT_RELEVANT[key]
    r = rel.score(spec_for(), title, abstract)
    assert r["class"] in ("weakly_related", "irrelevant"), (key, r)
    assert r["class"] not in rel.SELECTABLE


def test_similar_terminology_is_not_direct_evidence() -> None:
    sodium = rel.score(
        spec_for(),
        "Graphene anodes for sodium-ion batteries",
        "Graphene anodes in sodium-ion batteries and their capacity.",
    )
    assert sodium["class"] == "related_background"  # subject matches, outcome does not


def test_relevance_components_are_documented() -> None:
    r = rel.score(spec_for(), *RELEVANT[0])
    assert set(r["components"]) == {"subject", "outcome", "title", "subquestions", "full_text"}
    assert sum(c["weight"] for c in r["components"].values()) == pytest.approx(1.0)
    assert r["components"]["full_text"]["value"] is None  # not retrieved yet
    assert all(c["basis"] for c in r["components"].values())
    assert r["distinctive_subject_terms"] == ["graphene"]  # "anode" is generic in the field
    assert r["reason"] and r["method"]


def test_full_text_that_does_not_support_the_subject_is_excluded() -> None:
    title, abstract = RELEVANT[0]
    text = f"{FIXTURE} This page is about bread. " * 40
    r = rel.score(spec_for(), title, abstract, text)
    assert r["class"] == "weakly_related"
    assert "does not mention the subject" in r["reason"]
    good = rel.score(spec_for(), title, abstract, f"{FIXTURE} graphene anode capacity. " * 40)
    assert good["class"] == "directly_relevant"
    assert good["components"]["full_text"]["value"] > 0.5


# ---- 2. metadata integrity ------------------------------------------------------------------


@pytest.mark.parametrize(
    "title",
    [
        "Microsoft Word - Manuscript_Revised",
        "Microsoft Word - Mn3O4graphene arxiv",
        "paper.pdf",
        "main.tex",
        "Untitled",
        "manuscript",
        "draft_v2_final",
        "",
    ],
)
def test_filename_like_pdf_titles_are_recognised(title: str) -> None:
    assert filename_like(title) is not None


def test_real_titles_are_not_flagged() -> None:
    assert filename_like("A high capacity graphene-based electrode for lithium batteries") is None


def test_provider_metadata_takes_precedence_over_pdf_title() -> None:
    title, basis, rejected = choose_title(
        "Mn3O4-Graphene Hybrid as a High Capacity Anode Material",
        "arxiv",
        "Microsoft Word - Mn3O4graphene arxiv",
        "search title",
    )
    assert title.startswith("Mn3O4-Graphene") and basis == "provider metadata (arxiv)"
    assert rejected == "word-processor file name prefix"
    # a good document title is used only when no provider title exists
    title, basis, _ = choose_title(None, "searxng", "Real Document Title Here", "search title")
    assert (title, basis) == ("Real Document Title Here", "retrieved page or document title")
    # a filename-like document title never replaces anything
    title, basis, rejected = choose_title(None, "searxng", "Microsoft Word - x", "Search title")
    assert (title, basis) == ("Search title", "search result title") and rejected


ATOM = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
<entry>
<id>http://arxiv.org/abs/1009.3923v2</id>
<updated>2010-10-01T00:00:00Z</updated><published>2010-09-20T00:00:00Z</published>
<title>Fixture: Mn3O4-Graphene Hybrid
 as an Anode Material</title>
<summary>SYNTHETIC TEST FIXTURE. Graphene hybrid anode with high capacity.</summary>
<author><name>A. Author</name></author><author><name>B. Author</name></author>
<arxiv:doi>10.1000/fixture.1</arxiv:doi>
<arxiv:journal_ref>Fixture Journal 1 (2010) 1</arxiv:journal_ref>
<arxiv:primary_category term="cond-mat.mtrl-sci"/>
<link href="http://arxiv.org/abs/1009.3923v2" rel="alternate" type="text/html"/>
<link title="pdf" href="https://arxiv.org/pdf/1009.3923v2" rel="related" type="application/pdf"/>
</entry>
<entry>
<id>http://arxiv.org/abs/2502.07070v1</id><published>2025-02-10T00:00:00Z</published>
<title>Fixture without journal</title><summary>SYNTHETIC.</summary>
<link title="pdf" href="https://arxiv.org/pdf/2502.07070v1" rel="related" type="application/pdf"/>
</entry>
</feed>"""


class _Fetched:
    def __init__(self, body: bytes) -> None:
        self.body = body

    def text(self) -> str:
        return self.body.decode()


class _Client:
    def __init__(self, body: bytes) -> None:
        self.body = body

    def fetch(self, url: str, **kw: Any) -> _Fetched:
        return _Fetched(self.body)


def test_arxiv_metadata_is_preserved_and_preprints_identified() -> None:
    b = ScholarlyBackend("arxiv", "https://export.arxiv.org", _Client(ATOM.encode()))  # type: ignore[arg-type]
    first, second = b.search("x", 5)
    assert first["title"] == "Fixture: Mn3O4-Graphene Hybrid as an Anode Material"
    assert first["authors"] == ["A. Author", "B. Author"]
    assert first["abstract"].startswith("SYNTHETIC TEST FIXTURE")
    assert (first["arxiv_id"], first["version"]) == ("1009.3923", "v2")
    assert first["published"] == "2010-09-20" and first["updated"] == "2010-10-01"
    assert first["doi"] == "10.1000/fixture.1"
    assert first["journal_ref"] == "Fixture Journal 1 (2010) 1"
    assert first["primary_category"] == "cond-mat.mtrl-sci"
    assert first["url"] == "https://arxiv.org/pdf/1009.3923v2"
    # still a preprint: a journal reference reported by the authors is not verified publication
    assert first["publication_type"] == "preprint"
    assert "journal reference (not verified)" in first["publication_type_basis"]
    assert second["publication_type"] == "preprint" and second["doi"] is None
    assert "no journal publication reported" in second["publication_type_basis"]


@pytest.mark.parametrize(
    ("wtype", "stype", "expected"),
    [
        ("article", "journal", "journal_article"),
        ("article", "repository", "preprint"),
        ("preprint", "", "preprint"),
        ("proceedings-article", "", "conference_paper"),
        ("article", "conference", "conference_paper"),
        ("dataset", "", "other"),
        ("article", "", "unknown"),  # no evidence of where it was published
        ("", "", "unknown"),
    ],
)
def test_openalex_publication_types(wtype: str, stype: str, expected: str) -> None:
    loc = {"source": {"type": stype}} if stype else {}
    out = _openalex_type({"type": wtype}, loc)
    assert out["publication_type"] == expected
    assert "provider-reported" in out["publication_type_basis"]


def _source(**body: Any) -> ResearchSourceRow:
    return ResearchSourceRow(
        id="s1",
        research_id="r1",
        kind="scholarly",
        ref="https://arxiv.org/pdf/1009.3923v2",
        title=body.pop("title", "Provider Title"),
        provider="arxiv",
        status="acquired",
        trust="untrusted",
        body=body,
        created_at=NOW,
        updated_at=NOW,
    )


def test_reference_keeps_provider_and_pdf_metadata_apart() -> None:
    meta = {
        "title": "Provider Title",
        "authors": ["A. Author"],
        "published": "2010-09-20",
        "arxiv_id": "1009.3923",
        "version": "v2",
        "doi": "10.1000/fixture.1",
        "publication_type": "preprint",
        "publication_type_basis": "arXiv e-print",
        "abstract": "x",
    }
    ref = reference(
        _source(
            provider_metadata=meta,
            title_basis="provider metadata (arxiv)",
            document_metadata={"title": "Microsoft Word - Manuscript_Revised", "author": "pdf"},
            document_title_rejected="word-processor file name prefix",
        ),
        "S1",
    )
    assert ref["title"] == "Provider Title" and ref["title_basis"] == "provider metadata (arxiv)"
    assert ref["document_metadata"]["title"] == "Microsoft Word - Manuscript_Revised"
    assert ref["authors"] == ["A. Author"]  # the PDF's author field does not replace them
    assert (ref["arxiv_id"], ref["version"], ref["doi"]) == ("1009.3923", "v2", "10.1000/fixture.1")
    assert ref["publication_type"] == "preprint" and ref["kind"] == "scholarly"


def test_missing_metadata_stays_missing() -> None:
    ref = reference(_source(title="", provider_metadata={}), "S1")
    for key in ("authors", "published", "doi", "arxiv_id", "venue", "title"):
        assert key not in ref
    assert ref["publication_type"] == "unknown"
    assert ref["publication_type_basis"] == "not reported by a scholarly provider"


# ---- 3. text normalisation ------------------------------------------------------------------

RAW = (
    "1 Introduction\n"
    "Graphene anodes have been studied for lithium-\n"
    "ion batteries. The specific capa-\n"
    "city of Mn\n3\nO\n4\n-graphene hybrids reached 900 mAh/g at\n"
    "\n"
    "room temperature (Wang et al. 2010). The to tal capacity was\n"
    "higher than graphite (see Fig. 2). Total capacity and the total charge were measured.\n"
    "\n"
    "A second paragraph starts here with graphene anodes and lithium capacity data.\n"
    "REFERENCES\n"
    "[1] J. Smith, Graphene anodes and lithium-ion battery capacity. Fixture 1 (2010).\n"
)


def test_normalisation_repairs_and_keeps_the_original() -> None:
    n = nz.normalise(RAW)
    assert n.original == RAW  # the original is never changed
    assert "lithium-ion batteries" in n.text  # compound hyphen kept
    assert "specific capacity of" in n.text  # dehyphenated
    assert "Mn3O4-graphene" in n.text  # formula pieces joined, nothing removed
    assert "The total capacity" in n.text  # split word joined (vocabulary-based)
    assert "at room temperature" in n.text  # blank line inside a sentence joined
    for key in ("dehyphenated", "formula_joins", "split_words_joined", "blank_lines_joined"):
        assert n.repairs.get(key), key
    assert [t for _, t in n.headings] == ["1 Introduction", "REFERENCES"]
    assert n.references_start is not None
    # every normalised character maps back into the original
    for i, ch in enumerate(n.text):
        if ch.strip():
            assert RAW[n.origin[i]] == ch or ch == " "


def test_split_words_are_not_joined_without_evidence() -> None:
    n = nz.normalise("We went a long way in to the lab and found graphene samples.\n")
    assert "a long way in to" in n.text  # common words: never joined
    n = nz.normalise("The phospha te sample.\n")  # "phosphate" never occurs unsplit
    assert "phospha te" in n.text


def test_paragraph_boundaries_and_sentences() -> None:
    n = nz.normalise(RAW)
    spans = nz.sentences(n)
    texts = [s.text for s in spans]
    assert (
        "1 Introduction" in texts and next(s for s in spans if s.text == "1 Introduction").heading
    )
    assert any(t.startswith("The specific capacity of Mn3O4-graphene") for t in texts)
    # "et al." and "Fig. 2" do not end a sentence
    assert any("(Wang et al. 2010)." in t for t in texts)
    assert any("(see Fig. 2)." in t for t in texts)
    # a blank line after a full stop is a paragraph boundary
    assert "\n\nA second paragraph" in n.text
    assert all(s.in_references for s in spans if s.text.startswith("[1]"))


def test_sentence_quality_marks_fragments() -> None:
    n = nz.normalise("battery packs: a comparative study of cooling\n")
    (span,) = nz.sentences(n)
    q, notes = nz.quality(span)
    assert q == "limited"
    assert "starts mid-sentence" in notes and any("no sentence end" in x for x in notes)
    n = nz.normalise("Figure 3: Graphene anode capacity versus cycle number in a test cell.\n")
    assert nz.quality(nz.sentences(n)[0]) == ("limited", ["figure or table caption"])
    n = nz.normalise("Graphene anodes increased the lithium battery capacity by 20% in tests.\n")
    assert nz.quality(nz.sentences(n)[0]) == ("complete", [])


# ---- 4. evidence excerpts -------------------------------------------------------------------


def _doc(text: str, *, status: str = "complete", pages: list[list[int]] | None = None) -> Any:
    src = _source(provider_metadata={"publication_type": "preprint"})
    doc = ResearchDocumentRow(
        source_id="s1",
        format="pdf",
        status=status,
        text=text,
        body={"sections": [], "page_offsets": pages or [], "warnings": []},
        created_at=NOW,
    )
    return src, doc


PAGE1 = (
    f"{FIXTURE}\n"
    "Graphene anodes increased the lithium-ion battery\n"
    "capacity by 18% compared with graphite in labora-\n"
    "tory cells at room temperature.\n"
    "\n"
)
PAGE2 = (
    "In a second test, graphene anodes did not significantly change the lithium-ion\n"
    "battery capacity after 500 cycles.\n"
    "References\n"
    "Graphene anodes and lithium-ion battery capacity, Fixture Journal (2010).\n"
)


def test_evidence_is_complete_traceable_and_paged() -> None:
    text = PAGE1 + PAGE2
    src, doc = _doc(text, pages=[[1, 0], [2, len(PAGE1)]])
    items = ev.extract(spec_for(), "run", [(src, doc)])
    assert items, "expected evidence"
    for e in items:
        # exact quotation: the excerpt is the original text at its location
        assert text[e.location.char_start : e.location.char_end] == e.excerpt
        assert e.excerpt_quality == "complete"
        assert "\n" not in e.claim  # the claim is normalised, the excerpt is not
        assert not e.excerpt.startswith("Graphene anodes and lithium-ion battery capacity, Fix")
    first = next(e for e in items if "18%" in e.claim)
    assert first.claim == (
        "Graphene anodes increased the lithium-ion battery capacity by 18% compared with "
        "graphite in laboratory cells at room temperature."
    )
    assert "labora-\ntory" in first.excerpt  # the original keeps the hyphenation
    assert first.normalization and first.location.page == 1
    second = next(e for e in items if "500 cycles" in e.claim)
    assert second.location.page == 2
    assert any("preprint" in x for x in first.limitations)


def test_fragments_are_only_used_when_nothing_better_exists_and_are_marked() -> None:
    frag = "graphene anodes and lithium battery capacity in cells.\n"
    src, doc = _doc(frag, status="partial")
    items = ev.extract(spec_for(), "run", [(src, doc)])
    assert items and all(e.excerpt_quality == "limited" for e in items)
    assert any(x.startswith("limited excerpt:") for x in items[0].limitations)
    assert any("partial" in x for x in items[0].limitations)  # partial extraction disclosed
    assert items[0].excerpt == frag.strip()  # never completed or repaired
    # with a complete sentence available, the fragment is not used
    src, doc = _doc(frag + "\nGraphene anodes raised lithium battery capacity by 10% in tests.\n")
    items = ev.extract(spec_for(), "run", [(src, doc)])
    assert all(e.excerpt_quality == "complete" for e in items)


def test_generic_sentences_are_not_evidence() -> None:
    src, doc = _doc("The battery pack capacity was measured under airflow conditions in tests.\n")
    assert ev.extract(spec_for(), "run", [(src, doc)]) == []


# ---- 5. end-to-end synthetic workflow -------------------------------------------------------


def _inverted(text: str) -> dict[str, list[int]]:
    idx: dict[str, list[int]] = {}
    for n, w in enumerate(text.split()):
        idx.setdefault(w, []).append(n)
    return idx


def fixture_pdf(lines: list[str], title: str) -> bytes:
    """A one-page PDF whose text spans several lines and whose Info title is a file name."""
    ops = " ".join(f"({x}) Tj 0 -14 Td" for x in lines)
    cs = zlib.compress(f"BT /F1 11 Tf 72 712 Td {ops} ET".encode())
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /Contents 4 0 R "
        b"/Resources << /Font << /F1 << /Type /Font /Subtype /Type1 >> >> >> >>",
        b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(cs) + cs + b"\nendstream",
        f"<< /Title ({title}) >>".encode(),
    ]
    out = b"%PDF-1.4\n"
    for n, o in enumerate(objs, start=1):
        out += b"%d 0 obj " % n + o + b" endobj\n"
    return out + b"trailer << /Root 1 0 R /Info 5 0 R >>\n%%EOF"


PAPER = fixture_pdf(
    [
        "SYNTHETIC TEST FIXTURE (not research data).",
        "Graphene anodes increased the lithium-ion battery capa-",
        "city by 18% compared with graphite at room temperature.",
        "The specific capacity of graphene anodes remained stable over 300 cycles.",
    ],
    "Microsoft Word - Manuscript_Revised",
)
HTML_B = (
    f"<html><head><title>page</title></head><body><p>{FIXTURE} In a field study, graphene "
    "anodes did not significantly change lithium-ion battery capacity at high temperature."
    "</p></body></html>"
)
HTML_BAIT = (
    f"<html><head><title>page</title></head><body><p>{FIXTURE} This page is about bread, "
    "flour, water and ovens. " * 20 + "</p></body></html>"
)
HTML_OTHER = f"<html><body><p>{FIXTURE} Battery pack cooling and airflow.</p></body></html>"

WORKS = [
    # (path, title, abstract, OpenAlex type, source type)
    ("/paper-a.pdf", "Graphene anodes raise lithium-ion battery capacity (fixture)",
     "Graphene anodes and the lithium-ion battery capacity they reach.", "preprint", "repository"),
    ("/paper-b", "Graphene anodes and lithium-ion battery capacity in the field (fixture)",
     "Field study of graphene anode lithium-ion battery capacity.", "article", "journal"),
    ("/thermal", "Thermal dissipation in lithium-ion battery packs (fixture)",
     "Cooling of lithium-ion battery packs.", "article", "journal"),
    ("/bread", "Bread recipes (fixture)", "Flour and water.", "article", "journal"),
    ("/bait", "Graphene anodes for lithium-ion battery capacity (fixture, misleading)",
     "Graphene anode lithium-ion battery capacity.", "article", "journal"),
]  # fmt: skip


class Server(BaseHTTPRequestHandler):
    def log_message(self, *a: Any) -> None:
        pass

    def _send(self, body: bytes, ctype: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        base = f"http://public.test:{self.server.server_address[1]}"
        if path == "/works":
            res = [
                {
                    "id": f"https://openalex.example/W{n}",
                    "display_name": t,
                    "abstract_inverted_index": _inverted(a),
                    "type": wt,
                    "primary_location": {"source": {"type": st, "display_name": "Fixture"}},
                    "publication_date": "2024-01-02",
                    "open_access": {"oa_url": f"{base}{p}"},
                    "authorships": [{"author": {"display_name": "Test Author"}}],
                }
                for n, (p, t, a, wt, st) in enumerate(WORKS)
            ]
            self._send(json.dumps({"results": res}).encode(), "application/json")
        elif path == "/paper-a.pdf":
            self._send(PAPER, "application/pdf")
        else:
            page = {"/paper-b": HTML_B, "/bait": HTML_BAIT}.get(path, HTML_OTHER)
            self._send(page.encode(), "text/html; charset=utf-8")


@pytest.fixture(scope="module")
def port() -> Iterator[int]:
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Server)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv.server_address[1]
    srv.shutdown()


def test_end_to_end_relevance_metadata_and_excerpts(tmp_path: Path, port: int) -> None:
    rig = make(tmp_path, port, search=False)
    try:
        rid, out = full_run(rig, QUESTION, options={"max_sources": 4})
        acquire = stage(out, "acquire")["output"]
        # 5 candidates (the provider's result limit), source limit 4: only the 3 selectable
        # ones were retrieved; the limit is not filled with weakly related or irrelevant ones
        excluded = {
            x["ref"].rsplit("/", 1)[-1]: x["relevance"]["class"] for x in acquire["excluded"]
        }
        assert excluded == {
            "thermal": "weakly_related",
            "bread": "irrelevant",
        }
        research = rig.engine.get(rid)
        acquired = {s["ref"].rsplit("/", 1)[-1]: s for s in research["sources"]
                    if s["status"] == "acquired"}  # fmt: skip
        assert set(acquired) == {"paper-a.pdf", "paper-b", "bait"}
        assert all(s["kind"] == "scholarly" for s in acquired.values())
        # the misleading page left the evidence collection after its text was read
        after = acquire["excluded_after_full_text"]
        assert [x["ref"].rsplit("/", 1)[-1] for x in after] == ["bait"]
        assert after[0]["relevance"]["class"] == "weakly_related"
        # metadata: the provider title wins over the PDF's "Microsoft Word - ..." title
        a = acquired["paper-a.pdf"]
        assert a["title"] == "Graphene anodes raise lithium-ion battery capacity (fixture)"
        report = out["report"]["body"]
        refs = {r["url"].rsplit("/", 1)[-1]: r for r in report["references"]}
        assert refs["paper-a.pdf"]["title_basis"] == "provider metadata (openalex)"
        assert refs["paper-a.pdf"]["document_metadata"]["title"].startswith("Microsoft Word")
        assert refs["paper-a.pdf"]["publication_type"] == "preprint"
        assert refs["paper-b"]["publication_type"] == "journal_article"
        assert "bait" not in refs
        # evidence: exact quotations from the original text, complete sentences
        evidence = [e["body"] for e in out["evidence"]]
        assert evidence and {e["source_id"] for e in evidence} <= {
            acquired["paper-a.pdf"]["id"],
            acquired["paper-b"]["id"],
        }
        for e in evidence:
            doc = rig.engine.source(e["source_id"])["document"]
            loc = e["location"]
            assert doc["text"][loc["char_start"] : loc["char_end"]] == e["excerpt"]
        claims = [e["claim"] for e in evidence]
        assert any(
            c.startswith("Graphene anodes increased the lithium-ion battery capacity by 18%")
            for c in claims
        )
        # status layers keep retrieval, relevance, extraction, interpretation, verification apart
        rs = report["completeness"]["research_status"]
        assert rs["sources_retrieved"] == 3
        assert rs["sources_directly_relevant"] == 2
        assert rs["sources_excluded_after_retrieval"] == 1
        assert rs["candidates_not_retrieved"] == 3  # 2 at selection + 1 after reading
        assert rs["verified_conclusions"] == 0
        assert rs["scientific_interpretation"].startswith(("skipped", "unavailable", "completed"))
        md = out["report"]["markdown"]
        assert "## Research status" in md and "## Candidates not used" in md
        assert "relevance directly_relevant" in md
        assert "Microsoft Word" not in md.split("## References", 1)[1]
    finally:
        rig.db.close()


# ---- 5. real-PDF extraction defects (live OpenAlex/arXiv run, 2026-12-15) --------------------


def test_pdf_word_gaps_and_encoding_ligatures() -> None:
    from vector.tools import pdf as P

    # pdfTeX writes the interword space as a TJ offset, often exactly -250 (Times' space width);
    # kerning stays small. Word gaps from -150 down are spaces, kerning is not.
    codes = P.encoding_codes({"Differences": [2, P.Name("fi"), P.Name("ffi")]})
    font = P.Font(None, 1, False, codes)
    stream = b"BT /F1 10 Tf [(memory)-250(cost)-199.3(of)-60(f)20(ully)] TJ ET"
    stream += b" BT [(\x02gure)-333(e\x03cient)] TJ ET"
    text = P.interpret(stream, {"F1": font}).text
    assert text.splitlines() == ["memory cost offully", "figure efficient"]
    # a ToUnicode map without the ligature code falls back to the encoding's glyph name
    mapped = P.Font({b"a": "a"}, 1, False, {2: "fi"})
    assert P.interpret(b"BT /F1 10 Tf (\x02a) Tj ET", {"F1": mapped}).text == "fia"
    assert P.glyph_text("uni00E9") == "é" and P.glyph_text("one.oldstyle") == "1"
    assert P.glyph_text("notaglyph") is None


def test_small_capital_headings_running_lines_and_captions() -> None:
    title = "Transformer Acceleration with Dynamic Sparse Attention"
    raw = (
        "1 I NTRODUCTION\n"
        "Sparse attention reduces the cost of long sequences in\n"
        f"{title}\n"
        "transformer decoders.\n\n"
        f"{title}\n"
        "As shown in Figure 1, the sparse patterns are dynamic\n"
        "Figure 1. Visualization of attention weights from different heads.\n\n"
        "results.\n"
        "= SOFT MAX (\n\n"
        f"{title}\n"
        "R EFERENCES\n"
        "Roy, A., Saffar, M., Vaswani, A., and Grangier, D. Efficient content-based sparse "
        "attention with routing transformers. TACL, 9:53-68, 2021.\n"
    )
    n = nz.normalise(raw)
    heads = [t for _, t in n.headings]
    assert heads[0] == "1 INTRODUCTION" and "REFERENCES" in heads
    assert "results." not in heads and "= SOFT MAX (" not in heads
    assert n.references_start is not None
    assert n.repairs["running_lines_skipped"] == 3 and n.repairs["caption_breaks"] == 1
    texts = [s.text for s in nz.sentences(n)]
    # the sentence continues across the running header of the page break
    assert "Sparse attention reduces the cost of long sequences in transformer decoders." in texts
    # body text stops before the caption; the caption is its own (limited) sentence
    assert "As shown in Figure 1, the sparse patterns are dynamic" in texts
    assert all(s.in_references for s in nz.sentences(n) if s.text.startswith("Roy,"))


def test_bibliography_entries_and_table_cells_are_not_evidence() -> None:
    assert nz.is_reference_entry(
        "Roy, A., Saffar, M., Vaswani, A., and Grangier, D. Efficient content-based sparse "
        "attention with routing transformers."
    )
    assert nz.is_reference_entry("[12] A. Smith. Sparse attention. 2020.")
    assert not nz.is_reference_entry("Sparse attention, as Roy, A. showed, scales well.")
    assert nz.is_table_text(
        "Model Text Retrieval Image Avg Transformer 65.12 62.5 42.74 56.79 50.89 41.46"
    )
    assert not nz.is_table_text(
        "Graphene anodes increased capacity by 18% over 200 cycles at 25 C."
    )
    spec = spec_for()
    # no References heading was recognised: the entry and the table row are still not evidence
    text = (
        f"{FIXTURE}\n"
        "Graphene anodes increased the lithium-ion battery capacity by 18% in tests.\n\n"
        "Wang, H., Cui, L., and Yang, Y. Graphene anodes for lithium-ion battery capacity. "
        "Nature, 2010.\n\n"
        "Graphene anode lithium-ion battery capacity 372 744 810 920 1010 1100 mAh.\n"
    )
    src, doc = _doc(text)
    claims = [e.claim for e in ev.extract(spec, "run", [(src, doc)])]
    assert claims == ["Graphene anodes increased the lithium-ion battery capacity by 18% in tests."]
