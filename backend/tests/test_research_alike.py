"""Statements worded alike: which give the same result, which give another (deep research)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from vector.research import synthesis

OTHER = [
    "The superconducting transition of the film sets in at 92 K.|"
    "The superconducting transition of the film sets in at 39 K.",
    "The alloy recrystallised at 400 °C.|The alloy recrystallised at 650 °C.",
    "The polymer degrades at 350 °C.|The polymer degrades at 220 °C.",
    "The film became superconducting below 9 K.|The film became superconducting below 92 K.",
    "The coating remained stable for 1000 h.|The coating remained stable for 50 h.",
    "The coating is stable up to 1000 °C.|The coating is stable up to 400 °C.",
    "The battery retained its capacity for 10 years.|"
    "The battery retained its capacity for 2 years.",
    "The adhesive cures within 5 min.|The adhesive cures within 24 h.",
    "The adhesive cures after 5 min.|The adhesive cures after 60 min.",
    "The bearing ran for 200 h before seizure.|The bearing ran for 5000 h before seizure.",
    "Cracks formed after 100 h.|Cracks formed after 2000 h.",
    "Corrosion pits developed after 3 days.|Corrosion pits developed after 90 days.",
    "The glass transition was detected at 105 °C.|The glass transition was detected at 60 °C.",
    "The steel becomes brittle below -20 °C.|The steel becomes brittle below -100 °C.",
    "The magnet loses its magnetisation above 310 °C.|"
    "The magnet loses its magnetisation above 770 °C.",
    "The best hardness was obtained at 200 °C.|The best hardness was obtained at 550 °C.",
    "The strength peaks after 8 h.|The strength peaks after 48 h.",
    "The patients recovered after 5 days.|The patients recovered after 21 days.",
    "Half of the drug was eliminated within 2 h.|Half of the drug was eliminated within 36 h.",
    "The operating temperature should be kept below 80 °C.|"
    "The operating temperature should be kept below 200 °C.",
    "The reaction was complete after 10 min.|The reaction was complete after 240 min.",
    "The oil film collapsed at 150 °C.|The oil film collapsed at 320 °C.",
    "The shape memory alloy recovers its shape at 70 °C.|"
    "The shape memory alloy recovers its shape at 120 °C.",
    "The design needs 12 measurements.|The design needs 60 measurements.",
    "The device survived 5 experiments.|The device survived 80 experiments.",
    "The film thickness was 5 nm.|The film thickness was 5 µm.",
    "The hardness was 200 HV.|The hardness was 800 HV.",
    "The energy of the gap was 1.1 eV.|The energy of the gap was 1.1 meV.",
    "The strength was 300 MPa.|The strength was 300 GPa.",
    "The conductivity was 1.2 × 10^3 S/m.|The conductivity was 1.2 × 10^6 S/m.",
    "The conductivity was 1.2e3 S/m.|The conductivity was 1.2e6 S/m.",
    "Doping raised the conductivity threefold.|Doping raised the conductivity tenfold.",
    "Doping raised the conductivity by 5 %.|Doping raised the conductivity 5 times.",
    "The efficiency was 20 %.|The efficiency was 26 %.",
    "The efficiency was 76 %.|The efficiency was 99 %.",
    "The change was -5 %.|The change was 5 %.",
    "The efficiency is between 10 and 12 %.|The efficiency is between 30 and 35 %.",
    "The efficiency was high.|The efficiency was 5 %.",
    "The strength was 300 MPa at 20 °C.|The strength was 90 MPa at 20 °C.",
    "The strength rose from 300 to 400 MPa.|The strength rose from 300 to 900 MPa.",
    "The pressure limit is at 5 bar.|The pressure limit is at 50 bar.",
    "The seal leaks above 5 bar.|The seal leaks above 60 bar.",
]
SAME = [
    "The strength was 300 MPa at 20 °C.|The strength was 305 MPa at 25 °C.",
    "The strength was 300 MPa after 2 h.|The strength was 310 MPa after 10 h.",
    "The samples were annealed at 400 °C and became softer.|"
    "The samples were annealed at 450 °C and became softer.",
    "Ageing for 24 h improved the strength.|Ageing for 12 h improved the strength.",
    "Annealing at 400 °C for 2 h increased the conductivity.|"
    "Annealing at 500 °C for 1 h increased the conductivity.",
    "The strength was increased at 400 °C.|The strength was increased at 450 °C.",
    "The 316L steel was corrosion resistant.|The 316L steel was corrosion resistant (Table 2).",
    "The strength of Inconel 718 rose with ageing.|"
    "The strength of Inconel 718 rose by 8 % with ageing.",
    "Annealing softens copper (12).|Annealing softens copper (7).",
    "Annealing softens copper [Smith 2019].|Annealing softens copper [Lee 1998].",
    "Annealing softens copper (Smith et al., 2019; Lee, 1998).|"
    "Annealing softens copper (Khan, 1961).",
    "The strength was 300 MPa in 24 specimens.|The strength was 300 MPa in 60 specimens.",
    "The strength was 300 ± 5 MPa.|The strength was 302 ± 12 MPa.",
    "The strength was 300 MPa.|The strength was 0.3 GPa.",
    "The length was 5 mm.|The length was 0.5 cm.",
    "The strength rose under 5 kPa of argon.|The strength rose under 20 kPa of argon.",
    "Heating with 5 °C/min hardened the film.|Heating with 10 °C/min hardened the film.",
    "The strength rose at a load of 5 N.|The strength rose at a load of 50 N.",
    "The strength rose for 2 mm thick plates.|The strength rose for 6 mm thick plates.",
    "The strength rose between 20 and 100 °C.|The strength rose between 25 and 200 °C.",
    "The strength rose at temperatures of 400 °C.|The strength rose at temperatures of 500 °C.",
    "The efficiency was 8–10 %.|The efficiency was 9 %.",
    "Doping raised the conductivity by a factor of 5.|Doping raised the conductivity 5 times.",
    "The melting point is 1085 °C.|The melting point is 1358 K.",
    "The CO2 uptake increased with 3D printing.|The CO2 uptake increased with 3D printing [4].",
    "It recovers at 70 °C.|It recovers at 70 ◦C.",
    "It recovers at 70 °C.|It recovers at 70 degrees Celsius.",
]


# a word of change stands in the sentence, but the number is the result
CHANGE = [
    ("The improved cells had an efficiency of {} %.", 20, 26),
    ("The efficiency of the cells rose to {} %.", 20, 26),
    ("The enhanced cells remained in use for {} h.", 100, 3000),
    ("The strength of the steel dropped sharply above {} K.", 500, 900),
    ("The reduced graphene oxide film remained stable for {} h.", 50, 5000),
    ("The hardened steel fails at {} °C.", 300, 600),
    ("The hardness increased until {} h and then fell.", 4, 48),
    ("Resistance drops to zero below {} K.", 9, 92),
    ("The pump delivers {} litres per minute.", 12, 40),
    ("The fatigue life was {} cycles.", "10,000", "2,000,000"),
    ("The reactor runs at {} bar.", 10, 150),
    ("The motor turns at {} rpm.", 1500, 9000),
]
CIRCUMSTANCE = [
    ("Creatine increased strength{}.", " (p < 0.05)", " (p < 0.01)"),
    ("Creatine increased strength{}.", " (95 % CI 3 to 9)", ""),
    ("Welding at {} A increased the hardness of the joint.", 100, 140),
    ("Grinding at {} rpm improved the surface.", 1500, 3000),
    ("A dose of {} mg reduced pain.", 200, 400),
]


@pytest.mark.parametrize(("text", "a", "b"), CHANGE)
def test_a_word_of_change_does_not_hide_the_result(text: str, a: object, b: object) -> None:
    assert not _alike(text.format(a) + "|" + text.format(b))


@pytest.mark.parametrize(("text", "a", "b"), CIRCUMSTANCE)
def test_settings_and_statistics_are_no_result(text: str, a: object, b: object) -> None:
    assert _alike(text.format(a) + "|" + text.format(b))


def _alike(pair: str) -> bool:
    a, b = (SimpleNamespace(claim=x) for x in pair.split("|"))
    return synthesis._alike(a, b)  # type: ignore[arg-type]


@pytest.mark.parametrize("pair", OTHER)
def test_other_results_are_not_the_same(pair: str) -> None:
    assert not _alike(pair)


@pytest.mark.parametrize("pair", SAME)
def test_the_same_result_is_not_split_by_its_circumstances(pair: str) -> None:
    assert _alike(pair)
