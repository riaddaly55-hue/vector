"""LED drivers: series resistor, linear current source, buck and boost converters."""

from __future__ import annotations

import math
from typing import Any

E24 = (1.0, 1.1, 1.2, 1.3, 1.5, 1.6, 1.8, 2.0, 2.2, 2.4, 2.7, 3.0, 3.3, 3.6, 3.9, 4.3, 4.7, 5.1,
       5.6, 6.2, 6.8, 7.5, 8.2, 9.1)  # fmt: skip


def e24_up(x: float) -> float:
    """The next E24 value that is not smaller."""
    d = 10.0 ** math.floor(math.log10(x))
    for m in (*E24, 10.0):
        if m * d >= x * (1 - 1e-9):
            return m * d
    return 10 * d


def resistor(vin: float, vled: float, slope: float, amp: float, vary: float) -> dict[str, Any]:
    """``slope``: volts per ampere of the LED string; ``vary``: share the supply moves by."""
    drop = vin - vled
    if drop <= 0:
        raise ValueError(f"the supply ({vin:g} V) must be above the LED string ({vled:.3g} V)")
    ohm = e24_up(drop / amp)

    def current(v: float) -> float:
        # the string near its working point: vled + slope (i - amp)
        return max(0.0, (v - vled + slope * amp) / (ohm + slope))

    i = current(vin)
    lo, hi = current(vin * (1 - vary)), current(vin * (1 + vary))
    return {
        "ohm": ohm, "amp": i, "amp_low": lo, "amp_high": hi, "resistor_w": i * i * ohm,
        "resistor_w_high": hi * hi * ohm, "efficiency": 1 - i * ohm / vin, "loss_w": i * i * ohm,
    }  # fmt: skip


def linear(vin: float, vled: float, amp: float, dropout: float) -> dict[str, Any]:
    if vin < vled + dropout:
        raise ValueError(
            f"a linear driver needs at least {vled + dropout:.3g} V for this string "
            f"(dropout {dropout:g} V); the supply gives {vin:g} V"
        )
    return {"amp": amp, "efficiency": vled / vin, "loss_w": (vin - vled) * amp}


def switching(
    kind: str,
    vin: float,
    vled: float,
    slope: float,
    amp: float,
    khz: float,
    ripple: float,
    rds: float,
    vd: float,
    dcr: float,
    t_ns: float,
    out_uf: float,
) -> dict[str, Any]:
    """Continuous-conduction buck or boost with a diode. ``ripple``: inductor current peak to peak
    as a share of its mean. Duty follows from the volt-second balance with the losses included."""
    if kind == "buck" and vin <= vled:
        raise ValueError(f"a buck driver needs more than the {vled:.3g} V of the string")
    if kind == "boost" and vin >= vled:
        raise ValueError(f"a boost driver needs less than the {vled:.3g} V of the string")
    f, il = khz * 1000, amp
    duty = vled / vin if kind == "buck" else 1 - vin / vled
    for _ in range(200):
        il = amp if kind == "buck" else amp / (1 - duty)
        if kind == "buck":  # (vin - il(rds+dcr) - vo) D = (vo + vd + il dcr)(1-D)
            on, off = vin - il * (rds + dcr) - vled, vled + vd + il * dcr
        else:  # (vin - il(rds+dcr)) D = (vo + vd - vin + il dcr)(1-D)
            on, off = vin - il * (rds + dcr), vled + vd - vin + il * dcr
        if on <= 0 or off <= 0:
            raise ValueError("the losses are too large for these voltages: the driver cannot work")
        new = off / (on + off)
        if abs(new - duty) < 1e-12:
            break
        duty = 0.5 * (duty + new)
    if not 0.02 < duty < 0.95:
        raise ValueError(f"the duty cycle would be {duty:.3f}: choose another supply or string")
    swing = ripple * il
    henry = on * duty / (f * swing)
    rms2 = il * il + swing * swing / 12
    stress = vin + vd if kind == "buck" else vled + vd
    loss = {
        "switch": rms2 * rds * duty,
        "diode": vd * il * (1 - duty),
        "coil": rms2 * dcr,
        "switching": 0.5 * stress * il * t_ns * 1e-9 * 2 * f,
    }
    out = vled * amp
    farad = out_uf * 1e-6
    # ripple of the LED current: triangular (buck) or chopped (boost) current into C and the LED
    if kind == "buck":
        bare = swing
        dv = swing / (8 * f * farad) if farad else math.inf
    else:
        bare = il + swing / 2  # without a capacitor the LED current stops every period
        dv = amp * duty / (f * farad) if farad else math.inf
    led_pp = min(bare, dv / max(slope, 1e-9)) if farad else bare
    lost = sum(loss.values())
    return {
        "amp": amp, "duty": duty, "inductor_uh": henry * 1e6, "peak_a": il + swing / 2,
        "inductor_a": il, "inductor_pp_a": swing, "led_pp_a": led_pp, "switch_v": stress,
        "losses_w": loss, "loss_w": lost, "efficiency": out / (out + lost),
    }  # fmt: skip


def waves(
    kind: str, r: dict[str, Any], vin: float, vled: float, slope: float, khz: float,
    rds: float, vd: float, dcr: float, out_uf: float, periods: int = 6, steps: int = 400,
) -> dict[str, Any]:  # fmt: skip
    """The circuit in time (Runge-Kutta, fixed step) at the calculated duty, after settling: an
    independent check of mean current and ripple."""
    from vector.kernel.budget import check

    lu, d = r["inductor_uh"] * 1e-6, r["duty"]
    c, dt = out_uf * 1e-6, 1 / (khz * 1000 * steps)
    amp = r["amp"]
    direct = c <= 0 and kind == "buck"  # the coil feeds the LED alone
    if not direct and c <= 0:
        raise ValueError("a boost driver needs an output capacitor")
    if not direct and 3 * dt / (slope * c) > 200:
        raise ValueError(
            "the output capacitor is too small to smooth anything: give a larger one, or 0 for a "
            "buck driver"
        )
    # small steps when the capacitor and the LED are faster than a period
    sub = 1 if direct else max(1, math.ceil(3 * dt / (slope * c)))

    def rate(i: float, v: float, on: bool) -> tuple[float, float]:
        led = i if direct else max(0.0, amp + (v - vled) / slope)
        vo = vled + slope * (i - amp) if direct else v
        if kind == "buck":
            u = (vin - i * rds if on else -vd) - i * dcr - vo
            return u / lu, 0.0 if direct else (i - led) / c
        u = vin - i * dcr - (i * rds if on else v + vd)
        return u / lu, ((0.0 if on else i) - led) / c

    i, v = r["inductor_a"], vled
    settle = 300
    rows: list[list[float]] = []
    total = 0.0
    # the switch turns off exactly between two steps, so the duty is not rounded
    first = min(steps - 1, max(1, round(d * steps)))
    for k in range(settle + periods):
        check()
        for s in range(steps):
            on = s < first
            h = (d / first if on else (1 - d) / (steps - first)) * dt * steps / sub
            for _ in range(sub):
                a1, b1 = rate(i, v, on)
                a2, b2 = rate(i + a1 * h / 2, v + b1 * h / 2, on)
                i, v = max(0.0, i + a2 * h), v + b2 * h
            if k >= settle:
                led = i if direct else max(0.0, amp + (v - vled) / slope)
                share = (
                    d * (s + 1) / first if on else d + (1 - d) * (s + 1 - first) / (steps - first)
                )
                total += led * h * sub / (dt * steps)
                rows.append([(k - settle + share) / khz * 1000, i, led, float(on)])
    led_i = [x[2] for x in rows]
    return {
        "us": [x[0] for x in rows[::4]],
        "coil_a": [x[1] for x in rows[::4]],
        "led_a": led_i[::4],
        "mean_a": total / periods,
        "led_pp_a": max(led_i) - min(led_i),
        "coil_pp_a": max(x[1] for x in rows) - min(x[1] for x in rows),
    }


def flicker(hz: float, percent: float) -> dict[str, Any]:
    """Modulation of the light against IEEE 1789-2015: low risk and no effect level."""
    if hz < 90:
        low, none = 0.025 * hz, 0.01 * hz
    else:
        low, none = (0.08 * hz if hz <= 1250 else 100.0), (0.0333 * hz if hz <= 3000 else 100.0)
    low, none = min(low, 100.0), min(none, 100.0)
    state = "no effect" if percent <= none else "low risk" if percent <= low else "above low risk"
    return {"hz": hz, "percent": percent, "low_risk_percent": low, "no_effect_percent": none,
            "state": state}  # fmt: skip
