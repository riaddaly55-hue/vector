# Deep research: evidence (Directive #4, capability 16)

Live runs of 2026-12-27 in try mode against OpenAlex and arXiv. In this environment only arXiv
papers could be fetched: publishers and `doi.org` were not reachable, so their papers were tried
and are listed as refused. No model took part, except for putting the Arabic questions into English.

| Question | Answer | Confidence |
|---|---|---|
| Critical temperature of magnesium diboride | 38 to 40 K, middle 39.5 K (4 sources); accepted value 39 K | high |
| Thermal conductivity of graphene | 370 to 5300 W/(m·K), middle 2218 W/(m·K) (5 sources); suspended and supported samples differ | low |
| ما كفاءة الخلايا الشمسية البيروفسكايت؟ | 2.2 to 31.2 %, middle 17 % (3 sources, 2006 to today) | low |
| Young's modulus of PDMS | no value found in the papers that could be fetched, and said so | – |

* `answer.jpg`: the answer with its values on one scale. `source.jpg`: the sentence behind a value.
* `ar_answer.jpg`: an Arabic question. `chat.jpg`: the answer in the chat.

Automated: `backend/tests/test_deep_research.py` (values, units, agreement, copies, page
citations, the whole way against a local server) and `frontend/src/test/research.test.tsx`.

Security audit of 2026-12-27: not passed (3 high, 4 medium, 5 lower findings). All are fixed, with
tests in `backend/tests/test_untrusted_text.py`; the second audit is open.

Not done: independent review, reading of tables, papers of publishers tried live.
