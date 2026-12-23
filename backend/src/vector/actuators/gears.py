"""Gear rating and reducers.

* ``iso6336``: external involute pair. Geometry, ``ZH ZE Zε Zβ ZB`` and ``YF YS Yβ`` (method B)
  as in ISO 6336-2/-3:2006, ``KV`` by method C, life, lubricant, roughness and notch factors, and
  allowable stresses from ISO 6336-5 hardness lines. ``KHβ`` is an input: it depends on the shaft
  and housing stiffness.
* ``agma``: AGMA 2001-D04 as laid out in Shigley's *Mechanical Engineering Design*, ch. 14.
* ``planetary``, ``cycloidal``, ``harmonic``: kinematics, forces and geometry of the reducers.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from itertools import pairwise
from typing import Any, Literal

Heat = Literal["case_hardened", "through_hardened", "normalized"]


def inv(a: float) -> float:
    return math.tan(a) - a


def inv_solve(value: float) -> float:
    """Angle whose involute is ``value`` (bisection, to 1e-14 rad)."""
    if not 0 < value < 2:
        raise ValueError("the profile shifts give no working pressure angle")
    lo, hi = 0.0, 1.35
    for _ in range(80):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if inv(mid) < value else (lo, mid)
    return (lo + hi) / 2


#: where the ISO 6336-5 strength lines apply: HV, or HBW for normalized steel
HARDNESS: dict[str, tuple[int, int]] = {
    "case_hardened": (660, 800),
    "through_hardened": (200, 360),
    "normalized": (110, 210),
}


@dataclass(frozen=True)
class GearMaterial:
    heat: Heat = "case_hardened"
    hardness: float = 700.0  # HV for hardened steel, HBW for normalized
    e_mpa: float = 206000.0
    nu: float = 0.3
    sigma_hlim: float | None = None
    sigma_flim: float | None = None

    def limits(self) -> tuple[float, float]:
        """ISO 6336-5, quality MQ: allowable = A·hardness + B."""
        lo, hi = HARDNESS[self.heat]
        if self.sigma_hlim is None and not lo <= self.hardness <= hi:
            raise ValueError(
                f"{self.heat.replace('_', ' ')} steel is rated for a hardness of {lo} to {hi}"
            )
        if self.heat == "case_hardened":
            h, f = 1500.0, 461.0
        elif self.heat == "through_hardened":
            h, f = 1.313 * self.hardness + 373, 0.425 * self.hardness + 187
        else:
            h, f = 1.0 * self.hardness + 190, 0.455 * self.hardness + 69
        return self.sigma_hlim or h, self.sigma_flim or f


@dataclass(frozen=True)
class GearPair:
    z1: int
    z2: int
    mn: float  # mm
    b: float  # mm
    alpha_deg: float = 20.0
    beta_deg: float = 0.0
    x1: float = 0.0
    x2: float = 0.0
    haP: float = 1.0
    hfP: float = 1.25
    rho_fP: float = 0.38


def geometry(g: GearPair) -> dict[str, float]:
    an, be = math.radians(g.alpha_deg), math.radians(g.beta_deg)
    at = math.atan(math.tan(an) / math.cos(be))
    bb = math.asin(math.sin(be) * math.cos(an))
    d1, d2 = g.z1 * g.mn / math.cos(be), g.z2 * g.mn / math.cos(be)
    db1, db2 = d1 * math.cos(at), d2 * math.cos(at)
    awt = inv_solve(inv(at) + 2 * (g.x1 + g.x2) / (g.z1 + g.z2) * math.tan(an))
    a = (db1 + db2) / (2 * math.cos(awt))
    # tip shortening keeps the standard clearance
    k = (a - (d1 + d2) / 2) / g.mn - (g.x1 + g.x2)
    da1 = d1 + 2 * g.mn * (g.haP + g.x1 + k)
    da2 = d2 + 2 * g.mn * (g.haP + g.x2 + k)
    pbt = math.pi * g.mn * math.cos(at) / math.cos(be)
    path = (
        math.sqrt((da1 / 2) ** 2 - (db1 / 2) ** 2)
        + math.sqrt((da2 / 2) ** 2 - (db2 / 2) ** 2)
        - a * math.sin(awt)
    )
    return {
        "d1": d1, "d2": d2, "db1": db1, "db2": db2, "da1": da1, "da2": da2,
        "alpha_t": at, "alpha_wt": awt, "beta_b": bb, "center_distance": a,
        "eps_alpha": path / pbt,
        "eps_beta": g.b * math.sin(be) / (math.pi * g.mn),
        "undercut_x1": g.haP - g.z1 * math.sin(at) ** 2 / (2 * math.cos(be)),
    }  # fmt: skip


def tooth_form(g: GearPair, which: int, geo: dict[str, float]) -> dict[str, float]:
    """ISO 6336-3 method B: YF and YS for load at the outer point of single-pair contact."""
    z, x = (g.z1, g.x1) if which == 1 else (g.z2, g.x2)
    d, da = geo[f"d{which}"], geo[f"da{which}"]
    an, be, bb = math.radians(g.alpha_deg), math.radians(g.beta_deg), geo["beta_b"]
    zn = z / (math.cos(bb) ** 2 * math.cos(be))
    ea = geo["eps_alpha"] / math.cos(bb) ** 2
    e = (
        math.pi / 4
        - g.hfP * math.tan(an)
        - (1 - math.sin(an)) * g.rho_fP / math.cos(an)
    )  # fmt: skip
    gg = g.rho_fP - g.hfP + x
    h = 2 / zn * (math.pi / 2 - e) - math.pi / 3
    th = math.pi / 6
    for _ in range(200):
        new = 2 * gg / zn * math.tan(th) - h
        if abs(new - th) < 1e-13:
            break
        th = new
    if not 0 < th < math.pi / 2:
        raise ValueError("no tooth-root solution for this tooth form")
    s_fn = zn * math.sin(math.pi / 3 - th) + math.sqrt(3) * (gg / math.cos(th) - g.rho_fP)
    rho = g.rho_fP + 2 * gg**2 / (math.cos(th) * (zn * math.cos(th) ** 2 - 2 * gg))
    dn, dbn = zn, zn * math.cos(an)  # in units of mn from here on
    dan = dn + (da - d) / g.mn
    inner = math.sqrt((dan / 2) ** 2 - (dbn / 2) ** 2) - math.pi * math.cos(an) * (ea - 1)
    den = 2 * math.sqrt(inner**2 + (dbn / 2) ** 2)
    a_en = math.acos(dbn / den)
    ge = (math.pi / 2 + 2 * math.tan(an) * x) / zn + inv(an) - inv(a_en)
    a_fen = a_en - ge
    h_fe = 0.5 * (
        (math.cos(ge) - math.sin(ge) * math.tan(a_fen)) * den
        - zn * math.cos(math.pi / 3 - th)
        - gg / math.cos(th)
        + g.rho_fP
    )
    if s_fn <= 0 or h_fe <= 0 or rho <= 0:
        raise ValueError("no tooth-root solution for this tooth form")
    ell, qs = s_fn / h_fe, s_fn / (2 * rho)
    return {
        "YF": 6 * h_fe * math.cos(a_fen) / (s_fn**2 * math.cos(an)),
        "YS": (1.2 + 0.13 * ell) * qs ** (1 / (1.21 + 2.3 / ell)),
        "s_fn": s_fn, "h_fe": h_fe, "rho_f": rho, "qs": qs,
    }  # fmt: skip


def zone_factor(geo: dict[str, float]) -> float:
    at, aw = geo["alpha_t"], geo["alpha_wt"]
    return math.sqrt(
        2 * math.cos(geo["beta_b"]) * math.cos(aw) / (math.cos(at) ** 2 * math.sin(aw))
    )


def elasticity_factor(a: GearMaterial, b: GearMaterial) -> float:
    return math.sqrt(1 / (math.pi * ((1 - a.nu**2) / a.e_mpa + (1 - b.nu**2) / b.e_mpa)))


def single_pair_factor(g: GearPair, geo: dict[str, float], which: int) -> float:
    """ZB (pinion) or ZD (wheel): contact at the inner point of single-pair contact."""
    o = 3 - which
    z = (g.z1, g.z2)
    a = math.sqrt((geo[f"da{which}"] / geo[f"db{which}"]) ** 2 - 1) - 2 * math.pi / z[which - 1]
    b = (
        math.sqrt((geo[f"da{o}"] / geo[f"db{o}"]) ** 2 - 1)
        - (geo["eps_alpha"] - 1) * 2 * math.pi / z[o - 1]
    )
    if a <= 0 or b <= 0:
        return 1.0
    m = math.tan(geo["alpha_wt"]) / math.sqrt(a * b)
    eb = geo["eps_beta"]
    if g.beta_deg == 0:
        return max(1.0, m)
    return 1.0 if eb >= 1 else max(1.0, m - eb * (m - 1))


_K1_SPUR = {
    3: 2.1,
    4: 3.9,
    5: 7.5,
    6: 14.9,
    7: 26.8,
    8: 39.1,
    9: 52.8,
    10: 76.6,
    11: 102.6,
    12: 146.3,
}
_K1_HELICAL = {
    3: 1.9,
    4: 3.5,
    5: 6.7,
    6: 13.3,
    7: 23.9,
    8: 34.8,
    9: 47.0,
    10: 68.2,
    11: 91.4,
    12: 130.3,
}


KV_LIMIT = 2.071 / (2 * 0.357)  # m/s, where the speed term of method C peaks


def load_sharing(g: GearPair, geo: dict[str, float], line: float, quality: int, hard: bool
                 ) -> tuple[float, float]:  # fmt: skip
    """KHα and KFα, method C (ISO 6336-1 table): surface-hardened gears need one grade better."""
    eps = geo["eps_alpha"]
    cb = math.cos(math.radians(g.beta_deg)) ** 2
    grade = max(5, quality) + (1 if hard else 0)
    if g.beta_deg == 0:
        if line < 100 or grade > 9:
            return max(1.2, 3 / (4 - eps)), max(1.2, 1 / (0.25 + 0.75 / eps))
        k = {5: 1.0, 6: 1.0, 7: 1.0, 8: 1.1, 9: 1.2}[grade]
    else:
        if line < 100 or grade > 9:
            k = max(1.4, eps / cb / cb)
        else:
            k = {5: 1.0, 6: 1.0, 7: 1.1, 8: 1.2, 9: 1.4}[grade]
    return k, k


def dynamic_factor(
    g: GearPair, geo: dict[str, float], ft: float, ka: float, v: float, quality: int
) -> float:
    """KV, method C (ISO 6336-1): empirical, for solid steel gears below resonance.

    The factor's own parabola turns over at q = 2.9 m/s: beyond that (resonance and above) it is
    held at its peak, and ``iso6336`` reports that the method no longer applies."""
    u = g.z2 / g.z1
    line = max(100.0, ka * ft / g.b)
    q = min(KV_LIMIT, v * g.z1 / 100 * math.sqrt(u * u / (1 + u * u)))
    k3 = 2.0 if q <= 0.2 else 2.071 - 0.357 * q

    def kv(k1: float, k2: float) -> float:
        return 1 + (k1 / line + k2) * k3 * q

    spur = kv(_K1_SPUR[quality], 0.0193)
    if g.beta_deg == 0:
        return spur
    hel = kv(_K1_HELICAL[quality], 0.0087)
    eb = min(1.0, geo["eps_beta"])
    return spur - eb * (spur - hel)


def _loglog(n: float, pts: list[tuple[float, float]]) -> float:
    if n <= pts[0][0]:
        return pts[0][1]
    for (n0, y0), (n1, y1) in pairwise(pts):
        if n <= n1:
            return float(y0 * (y1 / y0) ** (math.log(n / n0) / math.log(n1 / n0)))
    return pts[-1][1]


def iso6336(
    g: GearPair,
    torque1_nm: float,
    rpm1: float,
    m1: GearMaterial | None = None,
    m2: GearMaterial | None = None,
    *,
    ka: float = 1.0,
    khb: float = 1.3,
    kha: float | None = None,
    kv: float | None = None,
    quality: int = 6,
    hours: float = 20000.0,
    visc40: float = 220.0,
    rz_flank: float = 4.0,
    rz_root: float = 16.0,
    meshes1: int = 1,
) -> dict[str, Any]:
    m1, m2 = m1 or GearMaterial(), m2 or GearMaterial()
    if not g.z2 / g.z1 >= 0.5 or not 0 <= g.beta_deg <= 45:
        raise ValueError("outside the method: ratio at least 0.5 and helix angle up to 45°")
    geo = geometry(g)
    if not 1.0 <= geo["eps_alpha"] < 2.5:
        raise ValueError(
            f"transverse contact ratio {geo['eps_alpha']:.2f} is outside 1.0-2.5: not continuous "
            "or not covered by the method"
        )
    ft = 2000 * torque1_nm / geo["d1"]
    v = math.pi * geo["d1"] * rpm1 / 60000
    u = g.z2 / g.z1
    kv_ = kv if kv is not None else dynamic_factor(g, geo, ft, ka, v, quality)
    fast = kv is None and v * g.z1 / 100 * math.sqrt(u * u / (1 + u * u)) > KV_LIMIT
    if kha is None:
        hard = "case_hardened" in (m1.heat, m2.heat)
        kha, kfa = load_sharing(g, geo, ka * ft / g.b, quality, hard)
    else:
        kfa = kha
    zh, ze = zone_factor(geo), elasticity_factor(m1, m2)
    ea, eb = geo["eps_alpha"], geo["eps_beta"]
    if g.beta_deg == 0:
        zeps = math.sqrt((4 - ea) / 3)
    elif eb < 1:
        zeps = math.sqrt((4 - ea) / 3 * (1 - eb) + eb / ea)
    else:
        zeps = math.sqrt(1 / ea)
    zbeta = 1 / math.sqrt(math.cos(math.radians(g.beta_deg)))
    sh0 = zh * ze * zeps * zbeta * math.sqrt(ft / (geo["d1"] * g.b) * (u + 1) / u)
    kh = ka * kv_ * khb * kha
    height = g.mn * (g.haP + g.hfP)
    bh = max(3.0, g.b / height)
    kfb = khb ** (bh * bh / (1 + bh + bh * bh))
    kf = ka * kv_ * kfb * kfa
    ybeta = 1 - min(1.0, eb) * min(30.0, g.beta_deg) / 120
    # lubricant, speed and roughness (ISO 6336-2, clause 12)
    hmin = min(max(850.0, min(m1.limits()[0], m2.limits()[0])), 1200.0)
    czl = hmin / 4375 + 0.6357
    zl = czl + 4 * (1 - czl) / (1.2 + 134 / visc40) ** 2
    czv = czl + 0.02
    zv = czv + 2 * (1 - czv) / math.sqrt(0.8 + 32 / max(v, 1e-6))
    r1, r2 = (geo[f"db{i}"] / 2 * math.tan(geo["alpha_wt"]) for i in (1, 2))
    rred = r1 * r2 / (r1 + r2)
    zr = min(1.2, (3 / (rz_flank * (10 / rred) ** (1 / 3))) ** (0.32 - 0.0002 * hmin))
    gears: list[dict[str, Any]] = []
    for which, m in ((1, m1), (2, m2)):
        form = tooth_form(g, which, geo)
        shl, sfl = m.limits()
        n = hours * 60 * rpm1 * (meshes1 if which == 1 else 1 / u)
        znt = _loglog(n, [(1e5, 1.6), (5e7, 1.0), (1e10, 0.85)])
        ynt = _loglog(n, [(1e3, 2.5), (3e6, 1.0), (1e10, 0.85)])
        zb = single_pair_factor(g, geo, which)
        sh = zb * sh0 * math.sqrt(kh)
        sf0 = ft / (g.b * g.mn) * form["YF"] * form["YS"] * ybeta
        sf = sf0 * kf
        slip = {"case_hardened": 0.0030, "through_hardened": 0.0064, "normalized": 0.0833}[m.heat]
        chi = (1 + 2 * form["qs"]) / 5
        ydelta = (1 + math.sqrt(slip * chi)) / (1 + math.sqrt(slip * 1.2))
        if m.heat == "normalized":
            yr = 5.306 - 4.203 * (rz_root + 1) ** 0.01
            yx = min(1.0, max(0.85, 1.03 - 0.006 * g.mn))
        else:
            yr = 1.674 - 0.529 * (rz_root + 1) ** 0.1
            yx = min(1.0, max(0.8, 1.05 - 0.01 * g.mn) if m.heat == "case_hardened"
                     else max(0.85, 1.03 - 0.006 * g.mn))  # fmt: skip
        shg = shl * znt * zl * zv * zr
        sfg = sfl * 2.0 * ynt * ydelta * yr * yx
        gears.append(
            {
                "z": g.z1 if which == 1 else g.z2,
                "YF": form["YF"],
                "YS": form["YS"],
                "ZB": zb,
                "sigma_H": sh,
                "sigma_F0": sf0,
                "sigma_F": sf,
                "sigma_Hlim": shl,
                "sigma_Flim": sfl,
                "cycles": n,
                "ZNT": znt,
                "YNT": ynt,
                "SH": shg / sh,
                "SF": sfg / sf,
            }
        )
    limits = {
        (f"{'pinion' if i == 0 else 'wheel'} {n}"): x[k]
        for i, x in enumerate(gears)
        for k, n in (("SH", "pitting"), ("SF", "root bending"))
    }
    weak = min(limits, key=lambda k: limits[k])
    return {
        "pair": asdict(g),
        "geometry": {k: math.degrees(x) if k[:3] in ("alp", "bet") else x for k, x in geo.items()},
        "forces": {"Ft_N": ft, "Fr_N": ft * math.tan(geo["alpha_wt"]),
                   "Fa_N": ft * math.tan(math.radians(g.beta_deg)), "v_m_s": v},
        "factors": {"KA": ka, "KV": kv_, "KHb": khb, "KHa": kha, "KFa": kfa, "KFb": kfb,
                     "ZH": zh, "ZE": ze,
                    "Zeps": zeps, "Zbeta": zbeta, "Ybeta": ybeta, "ZL": zl, "ZV": zv, "ZR": zr},
        "sigma_H0": sh0,
        "gears": gears,
        "weakest": weak,
        "min_SH": min(x["SH"] for x in gears),
        "min_SF": min(x["SF"] for x in gears),
        "min_safety": limits[weak],
        "kv_in_range": not fast,
        "assumed": [
            *(["KV: this speed is beyond method C (at or above the mesh resonance); the peak value "
               "is used. Do a resonance analysis (method B) before relying on the safeties"]
              if fast else []),
            f"KA = {ka:g} (shocks from the machine), tooth quality ISO 1328 grade {quality}",
            f"KHβ = {khb:g} (face load): it depends on shaft and housing stiffness",
            "ISO 6336-5 quality MQ steel where no allowable stress is entered",
            "no work hardening (ZW = 1), solid rims (YB = 1), standard 1.25/0.38 tool unless given",
        ],
    }  # fmt: skip


# ---- AGMA 2001-D04 (inch units inside, as printed)


def agma(
    np_: int,
    ng: int,
    pd_in: float,
    face_in: float,
    hp: float,
    rpm: float,
    *,
    j_p: float,
    j_g: float,
    hb_p: float,
    hb_g: float,
    lewis_p: float,
    lewis_g: float,
    qv: float = 6,
    cycles_p: float = 1e8,
    ko: float = 1.0,
    kr: float = 0.85,
    cp: float = 2300.0,
    alpha_deg: float = 20.0,
    ce: float = 1.0,
    cpm: float = 1.0,
    cma_abc: tuple[float, float, float] = (0.127, 0.0158, -0.930e-4),
) -> dict[str, Any]:
    """Spur pair, grade 1 through-hardened steel; J (geometry factor) comes from the AGMA charts."""
    dp, mg = np_ / pd_in, ng / np_
    v = math.pi * dp * rpm / 12
    wt = 33000 * hp / v
    bq = 0.25 * (12 - qv) ** (2 / 3)
    aq = 50 + 56 * (1 - bq)
    kv = ((aq + math.sqrt(v)) / aq) ** bq
    kv_limit = (aq + qv - 3) ** 2
    ks = [max(1.0, 1.192 * (face_in * math.sqrt(y) / pd_in) ** 0.0535) for y in (lewis_p, lewis_g)]
    ratio = max(0.05, face_in / (10 * dp))
    if face_in <= 1:
        cpf = ratio - 0.025
    elif face_in <= 17:
        cpf = ratio - 0.0375 + 0.0125 * face_in
    else:
        cpf = ratio - 0.1109 + 0.0207 * face_in - 0.000228 * face_in**2
    cma = cma_abc[0] + cma_abc[1] * face_in + cma_abc[2] * face_in**2
    km = 1 + cpf * cpm + cma * ce
    a = math.radians(alpha_deg)
    i = math.cos(a) * math.sin(a) / 2 * mg / (mg + 1)
    cycles = (cycles_p, cycles_p / mg)
    out: list[dict[str, float]] = []
    for k, (j, hb) in enumerate(((j_p, hb_p), (j_g, hb_g))):
        s = wt * ko * kv * ks[k] * pd_in / face_in * km / j
        st = 77.3 * hb + 12800
        yn = 1.3558 * cycles[k] ** -0.0178
        sc = cp * math.sqrt(wt * ko * kv * ks[k] * km / (dp * face_in) / i)
        sac = 322 * hb + 29100
        zn = 1.4488 * cycles[k] ** -0.023
        out.append({"bending_psi": s, "St_psi": st, "YN": yn, "SF": st * yn / kr / s,
                    "contact_psi": sc, "Sc_psi": sac, "ZN": zn,
                    "SH": sac * zn / kr / sc})  # fmt: skip
    return {"V_ft_min": v, "Wt_lbf": wt, "Kv": kv, "Ks": ks, "Km": km, "I": i, "gears": out,
            "speed_ok": v <= kv_limit}  # fmt: skip


# ---- reducers


def planetary(
    zs: int,
    zp: int,
    zr: int,
    planets: int = 3,
    fixed: Literal["ring", "sun", "carrier"] = "ring",
    input_: Literal["sun", "ring", "carrier"] = "sun",
    module_mm: float = 1.0,
    torque_in_nm: float = 1.0,
    rpm_in: float = 1000.0,
    mesh_efficiency: float = 0.985,
    load_sharing: float = 1.15,
) -> dict[str, Any]:
    """Willis equation, assembly and neighbour conditions, mesh forces and efficiency."""
    if zr != zs + 2 * zp:
        raise ValueError(f"a standard set needs zr = zs + 2 zp = {zs + 2 * zp}")
    if fixed == input_:
        raise ValueError("the fixed member cannot be the input")
    out_: str = ({"sun", "ring", "carrier"} - {fixed, input_}).pop()
    k = zr / zs
    # ωs + k ωr = (1 + k) ωc
    coef = {"sun": 1.0, "ring": k, "carrier": -(1 + k)}
    w: dict[str, float] = {fixed: 0.0, input_: rpm_in}
    w[out_] = -coef[input_] * rpm_in / coef[out_]
    ratio = rpm_in / w[out_]
    planet = w["carrier"] - zs / zp * (w["sun"] - w["carrier"])
    # Losses occur in the meshes at the power that rolls relative to the carrier.
    eta0 = mesh_efficiency**2  # sun-planet and planet-ring
    ts0 = torque_in_nm * coef["sun"] / coef[input_]
    rolling = ts0 * (w["sun"] - w["carrier"])  # per unit; sign gives the direction
    kk = k * (eta0 if rolling > 0 else 1 / eta0)
    t = {"sun": 1.0, "ring": kk, "carrier": -(1 + kk)}
    scale = torque_in_nm / t[input_]
    torque = {m: x * scale for m, x in t.items()}
    power_in = torque[input_] * w[input_]
    eff = -torque[out_] * w[out_] / power_in
    d_s = module_mm * zs
    ft = 2000 * abs(torque["sun"]) / (d_s * planets) * load_sharing
    centre = module_mm * (zs + zp) / 2
    gap = 2 * centre * math.sin(math.pi / planets) - module_mm * (zp + 2)
    return {
        "ratio": ratio, "fixed": fixed, "input": input_, "output": out_, "rpm": w,
        "planet_rpm": planet, "efficiency": eff, "torque_nm": torque,
        "tooth_force_n": ft, "center_distance_mm": centre,
        "ring_pitch_diameter_mm": module_mm * zr,
        "assembles": (zs + zr) % planets == 0,
        "planet_gap_mm": gap, "planets_fit": gap > 0,
        "simultaneous_mesh": zs % planets == 0,
    }  # fmt: skip


_LEWIS = [(12, 0.245), (13, 0.261), (14, 0.277), (15, 0.290), (16, 0.296), (17, 0.303),
          (18, 0.309), (19, 0.314), (20, 0.322), (21, 0.328), (22, 0.331), (24, 0.337),
          (26, 0.346), (28, 0.353), (30, 0.359), (34, 0.371), (38, 0.384), (43, 0.397),
          (50, 0.409), (60, 0.422), (75, 0.435), (100, 0.447), (150, 0.460), (300, 0.472),
          (400, 0.480)]  # fmt: skip


def lewis(z: float) -> float:
    """Lewis form factor of 20° full-depth teeth (Shigley, table 14-2), interpolated."""
    if z < 12:
        raise ValueError("the Lewis table starts at 12 teeth")
    for (z0, y0), (z1, y1) in pairwise(_LEWIS):
        if z <= z1:
            return y0 + (y1 - y0) * (z - z0) / (z1 - z0)
    return _LEWIS[-1][1]


def outline(
    z: int, module: float, alpha_deg: float = 20.0, x: float = 0.0, internal: bool = False,
    flank: int = 7,
) -> list[tuple[float, float]]:  # fmt: skip
    """Closed transverse tooth outline for drawing (involute flanks, plain root, no undercut);
    a tooth is centred on the +x axis. ``internal``: the inner edge of a ring gear, whose tooth
    space has the external outline of the same tooth count."""
    r, a = z * module / 2, math.radians(alpha_deg)
    rb = r * math.cos(a)
    ra = r + module * ((1.25 if internal else 1.0) + x)
    rf = r - module * ((1.0 if internal else 1.25) - x)
    half = (math.pi / 2 + 2 * x * math.tan(a)) / z  # half the tooth angle on the pitch circle

    def angle(rad: float) -> float:
        return half + inv(a) - inv(math.acos(min(1.0, rb / rad)))

    lo = max(rb, rf)
    while angle(ra) < 0:  # pointed teeth end at the point
        ra -= 0.02 * module
    side = [(lo + (ra - lo) * i / flank) for i in range(flank + 1)]
    pts: list[tuple[float, float]] = []
    for k in range(z):
        c = 2 * math.pi * k / z
        polar = [(rf, -angle(lo)), *((q, -angle(q)) for q in side)]
        polar += [(q, -t) for q, t in reversed(polar)]
        pts += [(q * math.cos(c + t), q * math.sin(c + t)) for q, t in polar]
    return pts


def _cycloid_point(n: int, rr: float, ecc: float, t: float) -> tuple[float, ...]:
    """Pin centre in the disc's frame at parameter t: position, inward unit normal, curvature."""
    x, y = rr * math.cos(t) - ecc * math.cos(n * t), rr * math.sin(t) - ecc * math.sin(n * t)
    xp = -rr * math.sin(t) + ecc * n * math.sin(n * t)
    yp = rr * math.cos(t) - ecc * n * math.cos(n * t)
    xq = -rr * math.cos(t) + ecc * n * n * math.cos(n * t)
    yq = -rr * math.sin(t) + ecc * n * n * math.sin(n * t)
    s = math.hypot(xp, yp)
    return x, y, -yp / s, xp / s, (xp * yq - yp * xq) / s**3


def cycloid_profile(
    lobes: int, pin_circle_r: float, pin_r: float, eccentricity: float, points: int = 721
) -> list[tuple[float, float]]:
    """Disc that rolls inside ``lobes + 1`` pins: the pin-centre path moved inwards by a pin
    radius along its normal."""
    out = []
    for i in range(points):
        x, y, nx, ny, _ = _cycloid_point(
            lobes + 1, pin_circle_r, eccentricity, 2 * math.pi * i / (points - 1)
        )
        out.append((x + pin_r * nx, y + pin_r * ny))
    return out


def hertz_line(force_n: float, length_mm: float, r1: float, r2: float, e_mpa: float = 206000.0,
               nu: float = 0.3) -> float:  # fmt: skip
    """Peak pressure of a line contact (MPa); a negative radius is concave."""
    curv = 1 / r1 + 1 / r2
    if curv <= 0:
        raise ValueError("the surfaces conform: no line contact")
    e_star = e_mpa / (2 * (1 - nu**2))
    return math.sqrt(force_n * curv * e_star / (math.pi * length_mm))


def cycloidal(
    lobes: int,
    pin_circle_d: float,
    pin_d: float,
    eccentricity: float,
    width_mm: float,
    torque_out_nm: float,
    rpm_in: float,
    discs: int = 2,
    output_pins: int = 8,
    output_circle_d: float | None = None,
) -> dict[str, Any]:
    """Cycloidal disc against fixed ring pins. Pin loads: rigid pins, load ∝ lever arm."""
    n = lobes + 1
    rr, rp = pin_circle_d / 2, pin_d / 2
    k1 = eccentricity * n / rr
    if not 0 < k1 < 1:
        raise ValueError(f"eccentricity must be below {rr / n:.3g} mm (shortening ratio below 1)")
    if 2 * rr * math.sin(math.pi / n) <= 2 * rp:
        raise ValueError("neighbouring ring pins overlap")
    # The disc is the inner offset of the pin-centre path, so it undercuts when the pin is larger
    # than the smallest convex radius of that path.
    convex = min(
        (1 / k for i in range(2000)
         if (k := _cycloid_point(n, rr, eccentricity, 2 * math.pi * i / 2000 / lobes)[4]) > 0),
        default=math.inf,
    )  # fmt: skip
    if rp >= convex:
        raise ValueError(f"the disc is undercut: pin diameter must be below {2 * convex:.3g} mm")
    # Load sharing: rigid ring pins, contact deflection ∝ lever arm of the contact normal.
    per_disc = torque_out_nm * 1000 / discs
    f_max = p_max = 0.0
    loaded = 0
    for step in range(24):
        t0 = 2 * math.pi * step / 24 / n
        pts = [_cycloid_point(n, rr, eccentricity, t0 + 2 * math.pi * i / n) for i in range(n)]
        lever = [max(0.0, x * ny - y * nx) for x, y, nx, ny, _ in pts]
        total = sum(q * q for q in lever)
        for q, pt in zip(lever, pts, strict=True):
            force = per_disc * q / total
            f_max = max(f_max, force)
            rho = 1 / pt[4] - rp if pt[4] else math.inf  # disc radius, negative where concave
            if force > 0:
                p_max = max(p_max, hertz_line(force, width_mm, rp, rho))
        loaded = max(loaded, sum(1 for q in lever if q > 0))
    ro = (output_circle_d or 0.6 * pin_circle_d) / 2
    profile = cycloid_profile(lobes, rr, rp, eccentricity, 40 * lobes + 1)
    return {
        "ratio": -lobes, "shortening": k1, "ring_pins": n, "loaded_pins": loaded,
        "max_pin_force_n": f_max,
        "max_output_pin_force_n": 4 * per_disc / (ro * output_pins),
        "smallest_convex_radius_mm": convex, "pin_pressure_mpa": p_max,
        "output_rpm": -rpm_in / lobes,
        "profile_mm": profile,
        "disc_outer_radius_mm": max(math.hypot(*p) for p in profile),
        "assumed": ["rigid pins and no clearance: real sets share the load less evenly",
                    "output pins share as a sine over half the circle"],
    }  # fmt: skip


def harmonic(
    flex_teeth: int,
    rated_torque_nm: float,
    rated_rpm: float = 2000.0,
    rated_life_h: float = 7000.0,
    segments: list[tuple[float, float, float]] | None = None,
    average_torque_limit_nm: float | None = None,
    peak_torque_limit_nm: float | None = None,
    stiffness: tuple[float, float, float, float, float] | None = None,
    torque_nm: float | None = None,
) -> dict[str, Any]:
    """Strain-wave gear with the circular spline fixed: cubic mean torque and bearing life.

    ``segments``: (output torque N·m, output rpm, seconds). ``stiffness``: K1, K2, K3 (N·m/rad)
    with the break torques T1, T2 of the maker's three-line curve.
    """
    circ = flex_teeth + 2
    ratio = flex_teeth / (circ - flex_teeth)
    out: dict[str, Any] = {"ratio": -ratio, "flex_teeth": flex_teeth, "circular_teeth": circ}
    if segments:
        num = sum(abs(n) * t * abs(q) ** 3 for q, n, t in segments)
        turns = sum(abs(n) * t for _, n, t in segments)
        time = sum(t for _, _, t in segments)
        if turns <= 0 or time <= 0:
            raise ValueError("the cycle has no motion")
        t_av = (num / turns) ** (1 / 3)
        n_av = turns / time
        n_in = n_av * ratio
        life = (
            math.inf if t_av == 0
            else rated_life_h * (rated_torque_nm / t_av) ** 3 * (rated_rpm / n_in)
        )  # fmt: skip
        peak = max(abs(q) for q, _, _ in segments)
        out |= {
            "average_torque_nm": t_av, "average_output_rpm": n_av, "average_input_rpm": n_in,
            "life_h": life if math.isfinite(life) else None, "peak_torque_nm": peak,
            "average_ok": None if average_torque_limit_nm is None
            else t_av <= average_torque_limit_nm,
            "peak_ok": None if peak_torque_limit_nm is None else peak <= peak_torque_limit_nm,
        }  # fmt: skip
    if stiffness and torque_nm is not None:
        k1, k2, k3, t1, t2 = stiffness
        q = abs(torque_nm)
        ang = min(q, t1) / k1 + max(0.0, min(q, t2) - t1) / k2 + max(0.0, q - t2) / k3
        out["windup_rad"] = ang
        out["windup_arcmin"] = math.degrees(ang) * 60
    return out
