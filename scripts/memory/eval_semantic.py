#!/usr/bin/env python3
"""Measure semantic memory retrieval end to end and choose the similarity floor.

    uv run --project backend python scripts/memory/eval_semantic.py [--models-dir DIR]

Builds a throw-away store, adds the memories below through ``MemoryService.remember`` (the same
path the user's API uses), and runs every query through ``MemoryService.for_context`` (the path
that feeds model context). Three query sets:

* ``paraphrase``: the expected memory shares no content word with the query (lexical retrieval
  cannot find it); some cross Arabic and English.
* ``lexical``: the query shares terms with the expected memory (must keep working).
* ``unrelated``: nothing in the store is relevant; any result is a false positive.

For each floor it reports hit@1 and hit@3 on paraphrase and lexical queries and the share of
unrelated queries that returned anything. The lexical-only baseline (no embedding model) is
reported alongside. Needs the voice extra and the pinned embedding model.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path

from vector.memory import MemoryService
from vector.memory.embeddings import load_embedder
from vector.memory.vector_index import SqliteVectorIndex
from vector.persistence import DB_FILENAME, Database

MEMORIES = {
    "units": "The owner prefers metric units for all engineering work.",
    "birthday": "My sister's birthday is on 3 March.",
    "module": "The prototype gearbox uses a module of 2 mm and 20 degree pressure angle.",
    "coffee": "I drink my coffee black, without sugar.",
    "allergy": "I am allergic to peanuts.",
    "car": "My car is a 2019 electric hatchback, charged at home overnight.",
    "deadline": "The thesis draft is due to the supervisor at the end of January.",
    "language": "Answer me in Arabic when I write in Arabic.",
    "printer": "The 3D printer in the workshop uses PETG filament at 240 C.",
    "doctor": "My dentist appointment is every six months at the city clinic.",
    "ar_city": "أسكن في مدينة الدار البيضاء.",
    "ar_sport": "أمارس السباحة ثلاث مرات في الأسبوع.",
    "ar_work": "أعمل مهندساً ميكانيكياً في شركة لصناعة المضخات.",
    "ar_food": "طعامي المفضل هو الكسكس يوم الجمعة.",
    "solar": "The roof solar array has 12 panels of 400 W each.",
    "python": "Use Python 3.12 and type hints in every project script.",
}

PARAPHRASE = [
    ("which measurement system do I like?", "units"),
    ("when should I congratulate my sibling?", "birthday"),
    ("what tooth size did we pick for the transmission?", "module"),
    ("how do I take my morning drink?", "coffee"),
    ("is there any food I must avoid?", "allergy"),
    ("what vehicle do I own?", "car"),
    ("when must the dissertation reach my advisor?", "deadline"),
    ("ما هو نظام القياس الذي أفضله؟", "units"),
    ("أين أعيش؟", "ar_city"),
    ("which city do I live in?", "ar_city"),
    ("what exercise do I do?", "ar_sport"),
    ("ما هي مهنتي؟", "ar_work"),
    ("what is my job?", "ar_work"),
    ("what is my favourite dish?", "ar_food"),
    ("how much power can the rooftop photovoltaics produce?", "solar"),
    ("which programming language version should my code target?", "python"),
]

LEXICAL = [
    ("what module does the gearbox use?", "module"),
    ("coffee", "coffee"),
    ("solar panels", "solar"),
    ("PETG filament temperature", "printer"),
    ("dentist appointment", "doctor"),
    ("الكسكس", "ar_food"),
]

UNRELATED = [
    "what is the capital of Peru?",
    "explain quantum entanglement",
    "how tall is Mount Everest?",
    "write a haiku about autumn",
    "what is the boiling point of ethanol?",
    "who painted the Mona Lisa?",
    "ما هي عاصمة اليابان؟",
    "convert 5 miles to feet",
    "recommend a jazz album",
    "what is a prime number?",
]


def run(svc: MemoryService, ids: dict[str, str]) -> dict[str, object]:
    by_id = {v: k for k, v in ids.items()}

    def top(q: str) -> list[str]:
        return [
            by_id.get(r.id, "?") for r in svc.for_context(q, project_id=None, conversation_id=None)
        ]

    out: dict[str, object] = {}
    for name, cases in (("paraphrase", PARAPHRASE), ("lexical", LEXICAL)):
        h1 = h3 = 0
        misses = []
        for q, want in cases:
            got = top(q)
            h1 += bool(got) and got[0] == want
            h3 += want in got[:3]
            if want not in got[:3]:
                misses.append({"query": q, "want": want, "got": got[:3]})
        out[name] = {"n": len(cases), "hit@1": h1, "hit@3": h3, "misses": misses}
    fps = [{"query": q, "got": top(q)[:3]} for q in UNRELATED]
    fps = [f for f in fps if f["got"]]
    out["unrelated"] = {"n": len(UNRELATED), "with_results": len(fps), "examples": fps[:5]}
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    ap.add_argument(
        "--models-dir", type=Path, default=Path(base) / "vector" / "models" / "embeddings"
    )
    ap.add_argument("--floors", default="0.78,0.80,0.82,0.84,0.86")
    args = ap.parse_args()
    embedder, why = load_embedder(args.models_dir)
    if embedder is None:
        print(why, file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory() as tmp:
        db = Database.open(Path(tmp) / DB_FILENAME)
        lexical = MemoryService(db)
        ids = {}
        for key, text in MEMORIES.items():
            rep = lexical.remember(text, actor="user:owner")
            ids[key] = rep.created[0]
        report: dict[str, object] = {"memories": len(MEMORIES), "model": embedder.model}
        report["lexical_only"] = run(lexical, ids)
        index = SqliteVectorIndex(Path(tmp) / "vectors.db", embedder)
        t0 = time.perf_counter()
        MemoryService(db, index=index).sync_index()
        report["embed_ms_per_memory"] = round((time.perf_counter() - t0) * 1000 / len(MEMORIES), 1)
        for floor in [float(f) for f in args.floors.split(",")]:
            svc = MemoryService(db, index=index, semantic_floor=floor)
            t0 = time.perf_counter()
            res = run(svc, ids)
            n = len(PARAPHRASE) + len(LEXICAL) + len(UNRELATED)
            res["query_ms"] = round((time.perf_counter() - t0) * 1000 / n, 1)
            report[f"floor_{floor:.2f}"] = res
        index.close()
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
