"""Deep research (Directive #4, capability 16): numbers with units, the values of a property,
their agreement, page citations, other copies of a paper, the PDF process and the chat path.

The papers here are invented test fixtures served locally; no website is reached."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest

from tests.test_research import full_run, make, pdf
from vector.core.engines import RECOGNISERS
from vector.papers import reader
from vector.research import acquisition, figures, normalize, question, synthesis, units
from vector.research.sources import SourceCandidate
from vector.tools.scholarly import arxiv_words, open_copies


@pytest.mark.parametrize(
    ("text", "kind", "low", "high"),
    [
        ("a strength of 600 MPa was found", "stress", 600, 600),
        ("from 250 to 500 MPa", "stress", 250, 500),
        ("between 0.25 and 0.5 GPa", "stress", 250, 500),
        ("370–600 W/mK", "heat conductivity", 370, 600),
        ("5000 W m−1K−1", "heat conductivity", 5000, 5000),
        ("(4.84±0.44)×103 to (5.30±0.48)×103 W/mK", "heat conductivity", 4840, 5300),
        ("an efficiency of 26.3%", "share", 26.3, 26.3),
    ],
)
def test_numbers_with_units(text: str, kind: str, low: float, high: float) -> None:
    got = [n for n in units.numbers(text) if n.kind == kind]
    assert len(got) == 1
    assert (got[0].low, got[0].high) == pytest.approx((low, high))
    assert text[got[0].start : got[0].end].strip(" )").endswith(got[0].text[-3:])


@pytest.mark.parametrize(
    "text", ["in 2015", "Fig. 5a", "see [12]", "12 samples", "10 minutes later"]
)
def test_plain_numbers_are_not_values(text: str) -> None:
    assert not [
        n for n in units.numbers(text) if n.kind in ("stress", "heat conductivity", "share")
    ]


def ask(text: str) -> figures.Asked:
    a = figures.asked(question.understand(text))
    assert a is not None
    return a


COPPER = "What is the thermal conductivity of copper?"


def read(text: str, q: str = COPPER, title: str = "On copper") -> list[dict[str, Any]]:
    return figures.of_source(ask(q), normalize.normalise(text), title, "")


def test_question_gives_property_and_subject() -> None:
    a = ask("What is the fatigue strength of additively manufactured Ti-6Al-4V?")
    assert a.name == "fatigue strength" and "Ti-6Al-4V".lower() in a.subject.lower()
    assert ask("How efficient are perovskite solar cells?").name == "efficiency"
    assert figures.asked(question.understand("Why did the Roman empire fall?")) is None


@pytest.mark.parametrize(
    "text",
    [
        # of another material, an error, a change
        "The thermal conductivity of air (0.025 W/mK) is small next to copper.",
        "The thermal conductivity of copper has an error of 12 W/mK.",
        "The thermal conductivity of copper was increased by 20 W/mK.",
    ],
)
def test_other_numbers_are_left_out(text: str) -> None:
    assert not [r for r in read(text) if r["subject_in_sentence"]]


def test_values_carry_sentence_place_and_kind() -> None:
    text = (
        "We study copper. The thermal conductivity of copper was 398 W/mK at 20 °C. "
        "Smith et al. [3] reported a thermal conductivity of copper of 385 W/mK. "
        "Our simulations predict a thermal conductivity of copper of 410 W/mK."
    )
    rows = read(text)
    assert [r["low"] for r in rows] == [398, 385, 410]
    assert [r["cited"] for r in rows] == [False, True, False]
    assert [r["computed"] for r in rows] == [False, False, True]
    assert all(r["written"] in text[r["start"] : r["end"]] for r in rows)


def test_short_names_other_materials_and_kelvin() -> None:
    q = "What is the critical temperature of magnesium diboride?"
    text = (
        "Superconductivity in magnesium diboride (MgB2) was found in 2001. "
        "The critical temperature of MgB2 is 39 K in our samples. "
        "In carbon-doped MgB2 the critical temperature was 22 K."
    )
    rows = read(text, q, "A study of superconductors")
    assert [r["variant"] for r in rows] == [False, True]
    got = figures.judge(ask(q), [{**r, "work": "w", "source_id": "s"} for r in rows])
    assert got is not None and got["unit"] == "K" and got["middle"] == pytest.approx(39)
    assert got["low"] == got["high"] and len(got["rows"]) == 2


def test_arabic_question_is_searched_in_english_and_kept() -> None:
    spec = question.understand("ما الموصلية الحرارية للنحاس؟")
    out = question.in_english(spec, "What is the thermal conductivity of copper?")
    assert out.question == spec.question and out.language == "ar"
    assert question.search_words(out) == "copper thermal conductivity"
    a = figures.asked(out)
    assert a is not None and (a.name, a.subject) == ("thermal conductivity", "copper")


@pytest.mark.parametrize(
    "text",
    [
        "The copper block sits on a thermal pad with a thermal conductivity of 6 W/mK.",
        "Copper has a much higher thermal conductivity than aluminium (237 W/mK).",
        "The thermal conductivity of copper is higher than that of steel, 45 W/mK.",
        "The thermal conductivity of copper oxide was 33 W/mK.",
        "The thermal conductivity of the copper alloy was 120 W/mK.",
        "A copper nanofluid with a thermal conductivity of 0.7 W/mK was pumped.",
        "Unlike aluminium, whose thermal conductivity is 237 W/mK, copper conducts heat well.",
        "Copper substrates were coated with a film whose thermal conductivity was 1.5 W/mK.",
        "If the thermal conductivity of copper were 1000 W/mK, the chip would stay cool.",
        "We require a thermal conductivity of copper above 380 W/mK.",
        "The thermal conductivity of copper is not 250 W/mK.",
    ],
)
def test_values_of_something_else_are_not_the_subjects(text: str) -> None:
    assert read(text) == []


@pytest.mark.parametrize(
    ("text", "value", "sure"),
    [
        ("Copper has a high thermal conductivity of 398 W/mK.", 398, True),
        ("Pure copper, a metal with a thermal conductivity of 400 W/mK, was used.", 400, True),
        ("Copper is a metal with a thermal conductivity of 400 W/mK.", 400, True),
        ("Copper’s thermal conductivity is 0.4 kW/mK.", 400, True),
        ("The thermal conductivity of silver is higher than that of copper, 401 W/mK.", 401, False),
        ("Copper is widely used and its thermal conductivity is 401 W/mK.", 401, False),
    ],
)
def test_the_owner_of_a_value(text: str, value: float, sure: bool) -> None:
    got = read(text)
    assert [r["low"] for r in got] == [value] and got[0]["owner"] is sure


def test_other_quantities_settings_and_degree_signs() -> None:
    def of(question_: str, text: str) -> list[tuple[float, float]]:
        ask = figures.asked(question.understand(question_))
        assert ask is not None
        rows = figures.of_source(ask, normalize.normalise(text), "", "")
        return [(round(r["low"], 2), round(r["high"], 2)) for r in rows]

    pla, melt = "What is the tensile strength of PLA?", "What is the melting point of gallium?"
    assert of(pla, "The tensile strength of PLA was 50 MPa and its modulus 3.5 GPa.") == [(50, 50)]
    assert of(pla, "PLA was printed at 200 bar; its tensile strength was 55 MPa.") == [(55, 55)]
    assert of(pla, "The tensile strength of PLA was tested with a preload of 0.1 MPa.") == []
    for sign in "°◦∘º˚":
        assert of(melt, f"The melting point of gallium is 29.8 {sign}C.") == [(29.8, 29.8)]
    assert of(melt, "The melting point of gallium is 85.6 °F.") == [(29.78, 29.78)]
    assert of(melt, "The melting point of gallium nitride is above 2500 °C.") == []
    assert of(melt, "The melting point of gallium is 30 °C and it was heated to 100 °C.") == [
        (30, 30)]  # fmt: skip


def test_quoted_or_unclear_values_never_give_high_confidence() -> None:
    ask = figures.asked(question.understand("What is the thermal conductivity of copper?"))
    assert ask is not None
    for kw, level in (({"own": False}, "medium"), ({"owner": False}, "low")):
        got = figures.judge(ask, rows_of(398, 401, 395, **kw))
        assert got is not None and got["confidence"] == level


#: said of something made of, laid on or compared with the subject: never surely the subject's own
NOT_SURELY = (
    "The measured thermal conductivity of the copper heat pipe was 20000 W/mK.",
    "The thermal conductivity of sintered copper wick was 40 W/mK.",
    "The thermal conductivity of solder on copper was 50 W/mK.",
    "Graphene surpasses copper, with a thermal conductivity of 5000 W/mK.",
    "Aluminium was used in place of copper because its thermal conductivity of 237 W/mK is enough.",
    "The uncertainty of the thermal conductivity of copper is 8 W/mK.",
    "The thermal conductivity of copper-nickel is 40 W/mK.",
    "SiC, unlike copper, has a thermal conductivity of 370 W/mK.",
    "Compared with copper, Inconel 718 has a thermal conductivity of 11 W/mK.",
    "Epoxy bonded to copper has a thermal conductivity of 0.3 W/mK.",
    "Copper was replaced by silver with a thermal conductivity of 429 W/mK.",
    "The thermal conductivity of copper and silver was 398 W/mK and 429 W/mK.",
    "An alloy of copper has a thermal conductivity of 120 W/mK.",
    "The thermal conductivity of the copper wire bundle was 90 W/mK.",
    "The copper honeycomb had a thermal conductivity of 12 W/mK.",
    "The paste for copper has a thermal conductivity of 6 W/mK.",
    "The adhesive for copper had a thermal conductivity of 6.2 W/mK.",
)
SURELY = (
    *(
        f"Copper has a thermal conductivity of {x}398 W/mK."
        for x in (
            "about ",
            "approximately ",
            "nearly ",
            "up to ",
            "more than ",
            "at least ",
            "ca. ",
            "some ",
            "the order of ",
            "over ",
        )
    ),
    "Copper has a thermal conductivity in the range of 398 to 398 W/mK.",
    "We measured a thermal conductivity of approximately 398 W/mK for copper.",
    "The measured thermal conductivity of copper was 398 W/mK.",
    "Copper, unlike steel, has a high thermal conductivity of 398 W/mK.",
    "The measured thermal conductivity was 398 W/mK for copper.",
    "The thermal conductivity of annealed copper foil was measured as 398 W/mK.",
    "Copper is a metal with a thermal conductivity of 398 W/mK.",
    "Assuming one-dimensional heat flow, the thermal conductivity of copper was 398 W/mK.",
    "We measured 398 W/mK for the thermal conductivity of copper.",
)


@pytest.mark.parametrize(("text", "sure"), [*((t, False) for t in NOT_SURELY),
                                            *((t, True) for t in SURELY)])  # fmt: skip
def test_only_a_plain_name_owns_a_value(text: str, sure: bool) -> None:
    """Second review: words behind or before the subject make another thing of it."""
    rows = [r for r in read(text) if r["owner"]]
    assert bool(rows) is sure and all(r["low"] == 398 for r in rows)


def rows_of(*values: float, **kw: Any) -> list[dict[str, Any]]:
    base = read("The measured thermal conductivity of copper was 398 W/mK.")[0]
    return [
        {**base, "low": v, "high": v, "work": f"w{i}", "source_id": f"s{i}", **kw}
        for i, v in enumerate(values)
    ]


@pytest.mark.parametrize(
    ("values", "level", "apart"),
    [
        ((398, 401, 395), "high", 0),
        ((398, 340), "medium", 0),
        ((398, 401, 200), "low", 0),
        ((398,), "low", 0),
        ((398, 401, 0.398), "low", 1),
    ],
)
def test_confidence_follows_agreement(values: tuple[float, ...], level: str, apart: int) -> None:
    got = figures.judge(ask(COPPER), rows_of(*values))
    assert got is not None and got["confidence"] == level
    assert len(got["apart"]) == apart
    assert all(a["possible_unit_slip"] for a in got["apart"])


def test_statements_with_other_numbers_do_not_say_the_same() -> None:
    from types import SimpleNamespace

    def alike(a: str, b: str) -> bool:
        x, y = (SimpleNamespace(claim=t) for t in (a, b))
        return synthesis._alike(x, y)  # type: ignore[arg-type]

    k = "The thermal conductivity of copper {} was {} W/mK at 300 K."
    assert not alike(k.format("nanofluid", 0.75), k.format("oxide", 33))
    assert not alike(k.format("oxide", 33), "The thermal conductivity of copper is well known.")
    assert alike(k.format("foil", 398), "The thermal conductivity of copper foil was 401 W/mK.")
    assert alike("Annealing softens copper.", "Annealing makes copper soft.")
    assert alike("It lasted 1,200 cycles.", "It lasted 1200 cycles.")
    # numbers that are no result: references, what was counted, circumstances, years
    rose = "Annealing increased the thermal conductivity of copper films"
    for more in (" [12].", " [3, 5–7].", " (Smith, 2019).", " (Fig. 3).", " at 400 °C.",
                 " after 2 h at 673 K.", " by 8 % in 24 samples [27].", " by 9 % in 41 samples."):  # fmt: skip
        assert alike(rose + ".", rose + more), more
        assert alike(rose + " by 8 % in 60 samples.", rose + more), more
    assert not alike(rose + " by 8 % at 400 °C.", rose + " by 40 % at 400 °C.")
    assert not alike(rose + " by 8 %.", rose + " to 8 W/mK.")
    for said in (
        "The alloy melts at {} °C.",
        "The coil failed after {} h.",
        "The peak lies near {} K.",
    ):
        assert not alike(said.format(1085), said.format(660)), said
        assert alike(said.format(1085), said.format(1083)), said
    assert alike(k.format("film", 0.75), "The thermal conductivity of the film was 750 mW/mK.")
    assert not alike(k.format("film", 0.75), "The thermal conductivity of the film was 750 W/mK.")


def _statements(tmp_path: Path, *texts: str) -> list[dict[str, Any]]:
    """The answer to a question without a value, from one paper for each text."""
    from types import SimpleNamespace

    spec = SimpleNamespace(english="q", concepts=["annealing", "thermal conductivity", "copper"])
    ev = [SimpleNamespace(id=f"e{i}", source_id=f"s{i}", claim=t, excerpt_quality="complete",
                          source_relevance="direct", evidence_type="finding",
                          location=SimpleNamespace(page=1)) for i, t in enumerate(texts)]  # fmt: skip
    src = {e.source_id: (SimpleNamespace(id=e.source_id), None) for e in ev}
    claims = [{"id": "c", "evidence_ids": [e.id for e in ev], "status": "supported"}]
    with pytest.MonkeyPatch.context() as m:
        m.setattr(synthesis.figures, "asked", lambda _s: None)
        m.setattr(synthesis, "work_of", lambda s: s.id)
        m.setattr(synthesis, "link", lambda *_a: "")
        out = synthesis.answer(spec, None, claims, ev, src, {k: k for k in src})  # type: ignore
    points: list[dict[str, Any]] = out["points"]
    return points


def test_papers_that_agree_are_not_split_by_their_references(tmp_path: Path) -> None:
    rose = "Annealing increased the thermal conductivity of copper films"
    got = _statements(tmp_path, f"{rose} [12].", f"{rose} [3].", f"{rose} [27].")
    assert got[0]["confidence"] == "high" and "3 independent" in got[0]["why"]
    got = _statements(tmp_path, f"{rose}.", f"{rose} by 8 %.", f"{rose} by 40 %.")
    assert got[0]["confidence"] == "low"
    assert "two independent sources say the same, but 1 worded alike gives other" in got[0]["why"]


def test_a_review_that_reports_a_result_is_shown_and_a_title_is_not(tmp_path: Path) -> None:
    told = "A review of {} studies showed that annealing increased the thermal conductivity of "
    told += "copper by {} %."
    got = _statements(tmp_path, *(told.format(a, b) for a, b in ((22, 8), (40, 9), (31, 8))))
    assert got and got[0]["confidence"] == "high"
    for title in ("An introduction to annealing and the thermal conductivity of copper.",
                  "A review of the thermal conductivity of annealed copper."):  # fmt: skip
        assert _statements(tmp_path, title) == []


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("Copper has a density of 8.96 g/cm3, twice the 4.5 g/cm3 of titanium.", [8960]),
        ("The density of copper is 8.96 g/cm3, 1.09 g/cm3 above that of iron.", [8960]),
        ("The density of copper is 8.96 g/cm3, 1.09 g/cm3 higher than iron.", [8960]),
    ],
)
def test_a_comparison_gives_no_second_value(text: str, want: list[float]) -> None:
    got = read(text, "What is the density of copper?")
    assert [round(r["low"]) for r in got] == want


def test_the_same_work_counts_once_and_quotes_are_not_own_results() -> None:
    same = [{**r, "work": "one"} for r in rows_of(398, 401, 395)]
    got = figures.judge(ask(COPPER), same)
    assert got is not None and got["sources"] == 1 and got["confidence"] == "low"
    quoted = figures.judge(ask(COPPER), rows_of(398, 401, 395, cited=True))
    assert quoted is not None and quoted["confidence"] != "high"
    assert figures.judge(ask(COPPER), []) is None


def test_measured_values_come_before_calculated_ones() -> None:
    rows = [*rows_of(398, 396), *rows_of(800, computed=True)]
    got = figures.judge(ask(COPPER), rows)
    assert got is not None and got["high"] == 398 and not got["calculated"]
    assert [r["counted"] for r in got["rows"]] == [True, True, False]
    only = figures.judge(ask(COPPER), rows_of(800, computed=True))
    assert only is not None and only["calculated"] and "calculated" in only["text"]


def test_source_text_cannot_become_markup() -> None:
    fig = figures.judge(ask(COPPER), rows_of(398))
    assert fig is not None
    row = {**fig["rows"][0], "label": "S1", "page": 2, "url": "https://x.test/a.pdf#page=2"}
    point = {
        "statement": "[click](https://evil.test) <img src=x> | *now*",
        "confidence": "low",
        "why": "one source",
        "citations": [{"label": "S1", "page": None, "url": ""}],
    }
    out = "\n".join(
        synthesis.lines({"text": "t", "figure": {**fig, "rows": [row]}, "points": [point]})
    )
    assert "[[S1, p. 2]](https://x.test/a.pdf#page=2)" in out
    assert r"\[click\](https://evil.test) \<img" in out  # shown as written, not as a link


def test_two_copies_of_one_work() -> None:
    a = synthesis.work_key("Fatigue of Printed Titanium: A Review", {"doi": "10.1/a"}, "x")
    assert a == synthesis.work_key("Fatigue of printed titanium — a review", {}, "y")
    assert synthesis.work_key("Notes", {"doi": "10.1/A"}, "x") == "10.1/a"


def test_open_copies_and_arxiv_words() -> None:
    work = {
        "best_oa_location": {"pdf_url": "https://pub.test/a.pdf"},
        "locations": [
            {"is_oa": True, "pdf_url": "http://plain.test/a.pdf"},
            {"is_oa": True, "pdf_url": "https://arxiv.org/pdf/1234.5678"},
        ],
    }
    got = open_copies(work)
    assert got[0].startswith("https://arxiv.org/") and all(u.startswith("https://") for u in got)
    words = arxiv_words("What is the fatigue strength of additively manufactured Ti-6Al-4V?")
    assert words[0] == "all:fatigue" and "all:the" not in words


# ---- reading ---------------------------------------------------------------------------------


def test_pdf_process_reads_pages_and_refuses_rubbish() -> None:
    pytest.importorskip("pypdfium2")
    got = reader.read(pdf(["First page about copper.", "Second page: 398 W/mK."]))
    assert got is not None and "398 W/mK" in got["text"] and got["metadata"]["pages"] == 2
    assert reader.read(b"%PDF-1.4 rubbish") is None
    assert reader.read(b"") is None


# ---- the whole way, served locally -------------------------------------------------------------

VALUES = {
    "/p1.pdf": "The thermal conductivity of copper was 398 W/mK in our experiment.",
    "/p2.pdf": "We measured the thermal conductivity of copper as 401 W/mK at room temperature.",
    "/p3.pdf": "The measured thermal conductivity of copper was 392 W/mK.",
}


class Papers(BaseHTTPRequestHandler):
    def log_message(self, *a: Any) -> None:
        pass

    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        base = f"http://public.test:{self.server.server_address[1]}"  # type: ignore[attr-defined]
        code, kind, body = 404, "text/plain", b"gone"
        if path == "/works":
            works = [
                {
                    "id": f"https://openalex.example/W{i}",
                    "display_name": f"Thermal conductivity of copper, study number {i}",
                    "type": "article",
                    "open_access": {"oa_url": f"{base}{p}"},
                    "best_oa_location": {"pdf_url": f"{base}{p}"},
                    "authorships": [],
                }
                for i, p in enumerate(["/p1.pdf", "/p2.pdf", "/p3.pdf", "/gone.pdf"], 1)
            ]
            # the same work again, from another place
            works.append({**works[0], "id": "https://openalex.example/W9"})
            works[-1]["open_access"] = {"oa_url": f"{base}/copy.pdf"}
            code, kind, body = 200, "application/json", json.dumps({"results": works}).encode()
        elif path in VALUES:
            code, kind = 200, "application/pdf"
            body = pdf(["An introduction to copper and its thermal conductivity.", VALUES[path]])
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def port() -> Iterator[int]:
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Papers)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv.server_address[1]
    srv.shutdown()


def test_answer_with_values_pages_and_confidence(tmp_path: Path, port: int) -> None:
    r = make(tmp_path, port, search=False)
    try:
        rid, out = full_run(r, COPPER)
        got = out["report"]["body"]["answer"]
        fig = got["figure"]
        assert (fig["low"], fig["high"], fig["unit"]) == (392, 401, "W/(m·K)")
        assert fig["confidence"] == "high" and fig["sources"] == 3
        assert {x["page"] for x in fig["rows"]} == {2}
        labels = {x["label"] for x in fig["rows"]}
        assert len(labels) == 3 and all(x.startswith("S") for x in labels)
        # each value is evidence whose text stands at its place in the source
        ev = {e["id"]: e for e in out["evidence"]}
        for x in fig["rows"]:
            e = ev[x["evidence_id"]]
            doc = r.engine.source(x["source_id"], around=0)["document"]
            loc = e["body"]["location"]
            assert x["written"] in doc["text"][loc["char_start"] : loc["char_end"]]
        assert "## Answer" in out["report"]["markdown"]
        # one work found twice is read once
        assert sum("study number 1" in s["title"] for s in r.engine.get(rid)["sources"]) == 1
        data, text = r.engine.answer("copper")
        assert data["value"] == 398 and data["confidence"] == "high" and "392 to 401" in text
        assert r.engine.answer("")[0]["id"] == rid
        with pytest.raises(Exception, match="no such research"):
            r.engine.answer("zirconium")
    finally:
        r.db.close()


def test_other_copies_are_limited_and_checked() -> None:
    class Web:
        def permits(self, url: str) -> bool:
            return "ok" in url

    c = SourceCandidate(kind="scholarly", ref="r", title="t", provider="p", metadata={})
    c.metadata["open_copies"] = ["https://no.test", 5, *[f"https://ok{i}.test" for i in range(4)]]
    assert acquisition._copies(c.metadata, Web()) == ["https://ok0.test", "https://ok1.test"]


@pytest.mark.parametrize(
    ("text", "tool"),
    [
        ("Research: What is the thermal conductivity of copper?", "research.start"),
        ("do deep research on the thermal conductivity of copper", "research.start"),
        ("What do papers report on the thermal conductivity of copper?", "research.start"),
        ("ابحث في الأوراق العلمية عن الموصلية الحرارية للنحاس", "research.start"),
        ("What did the research find?", "research.answer"),
        ("ما نتيجة البحث؟", "research.answer"),
        ("open the research workspace", None),
        ("What is the thermal conductivity of copper?", None),
        ("research", None),
    ],
)
def test_chat_starts_a_research_only_when_asked(text: str, tool: str | None) -> None:
    got = {i.tool_id for r in RECOGNISERS if (i := r(text))}
    assert ({tool} <= got) if tool else not {t for t in got if t.startswith("research.")}


@pytest.mark.parametrize(("question_", "text", "value"), [
    ("What is the yield strength of 316L stainless steel?",
     "316L stainless steel had a yield strength of 290 MPa.", 290),
    ("What is the yield strength of 316L stainless steel?",
     "The yield strength of as-built 316L stainless steel reached 550 MPa.", 550),
    ("What is the yield strength of 7075 aluminium?",
     "7075 aluminium has a yield strength of around 500 MPa.", 500),
    ("What is the yield strength of 7075 aluminium?",
     "The yield strength of 7075 aluminium is 500 MPa.", 500),
    ("What is the band gap of 4H-SiC?", "4H-SiC has a band gap of 3.26 eV.", 3.26),
])  # fmt: skip
def test_names_that_begin_with_a_digit(question_: str, text: str, value: float) -> None:
    asked = figures.asked(question.understand(question_))
    assert asked is not None
    rows = figures.of_source(asked, normalize.normalise(text), "A study")
    assert [(r["low"], r["owner"]) for r in rows] == [(value, True)]


@pytest.mark.parametrize("text", [
    "NbTi, an alloy of niobium, has a critical temperature of 9.8 K.",
    "Nb3Sn, a compound of niobium, has a critical temperature of 18 K.",
])  # fmt: skip
def test_an_alloy_of_the_subject_is_another_thing(text: str) -> None:
    asked = figures.asked(question.understand("What is the critical temperature of niobium?"))
    assert asked is not None
    rows = figures.of_source(asked, normalize.normalise(text), "A study")
    assert not any(r["owner"] for r in rows)


NAMES = (  # letters, digits last, digits first, hyphens, two words
    ("What is the yield strength of Inconel 718?", "Inconel 718"),
    ("What is the yield strength of AISI 304?", "AISI 304"),
    ("What is the yield strength of 316L stainless steel?", "316L stainless steel"),
    ("What is the yield strength of 6061 aluminium?", "6061 aluminium"),
    ("What is the yield strength of Ti-6Al-4V?", "Ti-6Al-4V"),
    ("What is the yield strength of PLA?", "PLA"),
    ("What is the yield strength of silicon carbide?", "silicon carbide"),
    ("What is the yield strength of copper?", "copper"),
)


@pytest.mark.parametrize(("question_", "name"), NAMES)
@pytest.mark.parametrize("form", [
    "{N} has a yield strength of 290 MPa.", "The yield strength of {N} is 290 MPa.",
    "The yield strength of {N} was found to be about 290 MPa.",
    "At 300 K, {N}'s yield strength is 290 MPa.", "We found that {N} has a yield strength of 290 MPa.",
    "We measured the yield strength of {N} as 290 MPa.", "The {N} samples showed a yield strength of 290 MPa.",
    "{N} is a common material with a yield strength of 290 MPa.",
])  # fmt: skip
def test_every_kind_of_name_in_every_plain_form(question_: str, name: str, form: str) -> None:
    asked = figures.asked(question.understand(question_))
    assert asked is not None
    rows = figures.of_source(asked, normalize.normalise(form.format(N=name)), "A study")
    assert [(r["low"], r["owner"]) for r in rows] == [(290.0, True)]


@pytest.mark.parametrize(("question_", "name"), NAMES)
@pytest.mark.parametrize("form", [
    "Haynes alloy is tougher than {N}, with a yield strength of 290 MPa.",
    "The weld in {N} had a yield strength of 290 MPa.",
    "{N} is weaker than Zylon, which has a yield strength of 290 MPa.",
    "The binder of {N} has a yield strength of 290 MPa.",
    "Haynes, a relative of {N}, has a yield strength of 290 MPa.",
    "Haynes's yield strength is 290 MPa, below that of {N}.",
    "The coating on {N} reached a yield strength of 290 MPa.",
    "Unlike {N}, Haynes alloy has a yield strength of 290 MPa.",
])  # fmt: skip
def test_no_kind_of_name_owns_the_value_of_another(question_: str, name: str, form: str) -> None:
    asked = figures.asked(question.understand(question_))
    assert asked is not None
    rows = figures.of_source(asked, normalize.normalise(form.format(N=name)), "A study")
    assert not any(r["owner"] for r in rows)
