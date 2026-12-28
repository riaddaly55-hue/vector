# Deep research: evidence (Directive #4, capability 16)

Live runs of 2026-12-27 in try mode against OpenAlex and arXiv. In this environment only arXiv
papers could be fetched: publishers and `doi.org` were not reachable, so their papers were tried
and are listed as refused. No model took part, except for putting the Arabic questions into English.

| Question | Answer | Confidence |
|---|---|---|
| Critical temperature of magnesium diboride | 39 to 40 K, middle 39 K (3 sources, two of them quoting others); accepted value 39 K | medium |
| Thermal conductivity of graphene | 370 to 5300 W/(m·K), middle 2218 W/(m·K) (5 sources); suspended and supported samples differ | low |
| ما كفاءة الخلايا الشمسية البيروفسكايت؟ | 3.8 to 17 % for single cells (2 sources); tandem, simulated and predicted values are shown apart | low |
| Young's modulus of PDMS | no value found in the papers that could be fetched, and said so | – |

* `answer.jpg`: the answer with its values on one scale. `source.jpg`: the sentence behind a value.
* `ar_answer.jpg`: an Arabic question. `chat.jpg`: the answer in the chat.

Automated: `backend/tests/test_deep_research.py` (values, units, agreement, copies, page
citations, the whole way against a local server) and `frontend/src/test/research.test.tsx`.

Security audit of 2026-12-27: not passed (3 high, 4 medium, 5 lower findings). All are fixed, with
tests in `backend/tests/test_untrusted_text.py`. The second audit closed 9 of the 12 and found 9 more (1 high,
4 medium, 4 lower), fixed the same day; the third look is open.

First independent review of 2026-12-27: 3/5. Values of other materials were given as the subject's ("copper on a pad with
6 W/(m·K)"), and lost degree signs hid values. Both are fixed with the reviewer's own sentences as tests.

Second and third review: 3/5 each. Now only a plain name owns a value, "about", "up to" and "in the range of" are read, and
so are names like "316L" and "4H-SiC". The fourth
review (3/5) found names ending in a number ("Inconel 718") unread and other materials taken as certain. Now a value counts as certain only
in a few plain sentence forms; a test runs eight kinds of names through eight right and eight wrong forms. The fifth review (3/5)
found statements with different numbers counted as agreeing, and the second value of a comparison taken for the subject; both are fixed.
The sixth review gave 3/5: references like [12] counted as results, and findings of review papers were dropped. Both are fixed with tests; the seventh is open.

Not done: reading of tables, papers of publishers tried live.
