"""Fit the effective blade section of each propeller family to UIUC wind-tunnel data.

    cd backend && uv run python ../scripts/fit_propeller_sections.py DATA_DIR FAMILY TRAIN[,TRAIN]

DATA_DIR holds files of the UIUC propeller database, volume 1 (m-selig.ae.illinois.edu/props):
NAME_geom.txt, NAME_static_*.txt, NAME_*_RPM.txt. Every other propeller of the family found there
is reported as held out. The printed parameters go into AIRFOILS in
backend/src/vector/flight/propeller.py; docs/flight.md has the split and the results.
"""

from __future__ import annotations

import re
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from scipy.optimize import minimize

from vector.flight.propeller import Airfoil, Propeller, analyze

Case = tuple[str, float, list[list[float]], list[tuple[float, float, float, float]]]
PREFIX = {"thin_electric": "apce_", "slow_flyer": "apcsf_"}
START = {
    "thin_electric": [6.2, -2.6, 1.6, 0.023, 0.05, -0.5],
    "slow_flyer": [6.2, -5.5, 1.9, 0.022, 0.02, -0.5],
}


def table(path: Path) -> list[list[float]]:
    rows = (ln for ln in path.read_text().splitlines() if re.match(r"^\s*[\d.]+\s", ln))
    return [[float(x) for x in ln.split()] for ln in rows]


def cases(root: Path, name: str) -> list[Case]:
    """One case per J sweep, plus one for the static run."""
    m = re.search(r"_([\d.]+)x", name)
    assert m
    d = float(m.group(1)) * 0.0254
    geom = table(root / f"{name}_geom.txt")
    out: list[Case] = []
    for f in sorted(root.glob(f"{name}_*.txt")):
        if "geom" in f.name:
            continue
        rows = table(f)
        if "static" in f.name:
            pts = [(r[0], 0.0, r[1], r[2]) for r in rows if r[0] >= 1500]
        else:  # CT <= 0.02: relative error loses its meaning near zero thrust
            rpm = float(f.stem.rsplit("_", 1)[1])
            pts = [(rpm, r[0], r[1], r[2]) for r in rows if r[1] > 0.02]
        if pts:
            out.append((f.stem, d, geom, pts))
    return out


def errors(job: tuple[Case, Airfoil, int, int]) -> list[tuple[float, float]]:
    (_, d, geom, pts), foil, n_el, most = job
    prop = Propeller(d, 2, *[[r[i] for r in geom] for i in range(3)], airfoil=foil)
    step = max(1, len(pts) // most) if most else 1
    out = []
    for rpm, j, ct, cp in pts[::step]:
        a = analyze(prop, rpm, j * rpm / 60 * d, n_el=n_el)
        out.append((a.CT / ct - 1, a.CP / cp - 1))
    return out


def section(x: list[float]) -> Airfoil:
    return Airfoil(
        cl_alpha=x[0],
        alpha0_deg=x[1],
        cl_max_1e5=x[2],
        cd_min_1e5=x[3],
        k_cd=x[4],
        alpha0_re_deg=x[5],
    )


def main() -> None:
    root, family, train = Path(sys.argv[1]), sys.argv[2], sys.argv[3].split(",")
    names = sorted(p.name[:-9] for p in root.glob(PREFIX[family] + "*_geom.txt"))
    fit = [c for n in train for c in cases(root, n)]
    with ProcessPoolExecutor(4) as pool:

        def cost(x: list[float]) -> float:
            ok = 4 < x[0] < 7 and 0.8 < x[2] < 2.2 and 0.005 < x[3] < 0.06 and 0 < x[4] < 0.2
            if not ok or not -3 < x[5] < 1:
                return 9.0
            jobs = [(c, section(list(x)), 14, 6) for c in fit]
            per = [
                sum(t * t + p * p for t, p in e) / len(e)
                for e in pool.map(errors, jobs, chunksize=2)
            ]
            return sum(per) / len(per)

        r = minimize(
            cost,
            START[family],
            method="Nelder-Mead",
            options={"maxiter": 260, "xatol": 2e-3, "fatol": 2e-6, "adaptive": True},
        )
        foil = section(list(r.x))
        print(family, [round(float(v), 4) for v in r.x], "cost", round(float(r.fun), 5))
        for n in names:
            tag = "train" if n in train else "HELD OUT"
            cs = cases(root, n)
            for c, e in zip(cs, pool.map(errors, [(c, foil, 40, 0) for c in cs]), strict=True):
                ct = 100 * sum(abs(a) for a, _ in e) / len(e)
                cp = 100 * sum(abs(b) for _, b in e) / len(e)
                print(f"{tag:8s} {c[0]:28s} CT {ct:5.1f} %  CP {cp:5.1f} %  n={len(e)}")


if __name__ == "__main__":
    main()
