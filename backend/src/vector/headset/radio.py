"""Link budgets for BLE, Wi-Fi and LoRa."""

from __future__ import annotations

import math
from typing import Any

#: free-space reference, then loss exponent and shadowing (dB) of the surroundings (typical values,
#: Rappaport; ITU-R P.1238 gives 2.8 to 3.0 for offices at 2.4 GHz)
PLACES = {
    "free": (2.0, 0.0),
    "outdoor": (2.4, 4.0),
    "indoor_open": (2.0, 3.0),
    "office": (3.0, 7.0),
    "building": (3.8, 9.0),
}
#: how far the loss exponents were measured, m; past it a reach is a guess
MEASURED_TO = {
    "free": math.inf,
    "outdoor": 10_000.0,
    "indoor_open": 100.0,
    "office": 100.0,
    "building": 100.0,
}
#: minimum sensitivity the standard asks of a receiver, dBm, 20 MHz, and the rate of one stream
#: (IEEE 802.11-2020 table 19-23, long guard interval)
WIFI = {
    "mcs0": (-82, 6.5), "mcs1": (-79, 13.0), "mcs2": (-77, 19.5), "mcs3": (-74, 26.0),
    "mcs4": (-70, 39.0), "mcs5": (-66, 52.0), "mcs6": (-65, 58.5), "mcs7": (-64, 65.0),
}  # fmt: skip
#: typical good receivers; the Bluetooth standard asks only for −70 dBm (−82 dBm for S=8)
BLE = {
    "1m": (-96, 1000.0),
    "2m": (-93, 2000.0),
    "coded_s2": (-100, 500.0),
    "coded_s8": (-104, 125.0),
}
#: signal to noise ratio a LoRa receiver still reads, dB (Semtech SX1276 data sheet)
LORA_SNR = {6: -5.0, 7: -7.5, 8: -10.0, 9: -12.5, 10: -15.0, 11: -17.5, 12: -20.0}


def free_space_db(d_m: float, mhz: float) -> float:
    """Friis: 20 log(4πd/λ)."""
    return 20 * math.log10(4 * math.pi * d_m * mhz * 1e6 / 299_792_458)


def path_db(d_m: float, mhz: float, place: str, tx_m: float = 1.7, rx_m: float = 1.7) -> float:
    """``tx_m``, ``rx_m``: antenna heights. Outdoors the wave reflected by the ground cancels the
    direct one far away: the loss is then at least 40 log d − 20 log(tx·rx) (two-ray model)."""
    n, _ = PLACES[place]
    one = free_space_db(1.0, mhz)
    loss = one + 10 * n * math.log10(d_m) if d_m > 1 else free_space_db(d_m, mhz)
    if place == "outdoor":
        loss = max(loss, 40 * math.log10(d_m) - 20 * math.log10(tx_m * rx_m))
    return loss


def reach_m(room_db: float, mhz: float, place: str, tx_m: float, rx_m: float) -> float:
    """Distance at which the path loss uses up ``room_db``."""
    lo, hi = -4.0, 9.0  # the loss grows with distance
    for _ in range(80):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if path_db(10**mid, mhz, place, tx_m, rx_m) < room_db else (lo, mid)
    return float(10**lo)


def lora_sensitivity(sf: int, bw_khz: float, noise_figure: float = 6.0) -> float:
    return -174 + 10 * math.log10(bw_khz * 1000) + noise_figure + LORA_SNR[sf]


def lora_airtime(
    payload: int, sf: int, bw_khz: float, cr: int = 1, preamble: int = 8, header: bool = True
) -> dict[str, float]:
    """Semtech AN1200.13. ``cr`` 1 to 4 means 4/5 to 4/8."""
    ts = 2**sf / (bw_khz * 1000)
    slow = 1 if ts > 0.016 else 0  # low data rate optimisation above 16 ms per symbol
    top = 8 * payload - 4 * sf + 28 + 16 - (0 if header else 20)
    n = 8 + max(math.ceil(top / (4 * (sf - 2 * slow))) * (cr + 4), 0)
    return {
        "symbol_ms": ts * 1000,
        "airtime_ms": ((preamble + 4.25) + n) * ts * 1000,
        "bit_rate_bps": sf * bw_khz * 1000 / 2**sf * 4 / (4 + cr),
    }


def reliable(margin_db: float, sd_db: float) -> float:
    """Chance that the margin survives log-normal shadowing."""
    if sd_db <= 0:
        return 1.0 if margin_db >= 0 else 0.0
    return 0.5 * math.erfc(-margin_db / sd_db / math.sqrt(2))


def link(
    *,
    mhz: float,
    tx_dbm: float,
    tx_dbi: float,
    rx_dbi: float,
    body_db: float,
    wall_db: float,
    sensitivity: float,
    distance_m: float,
    place: str,
    fade_db: float,
    tx_m: float = 1.7,
    rx_m: float = 1.7,
) -> dict[str, Any]:
    eirp = tx_dbm + tx_dbi
    fixed = eirp + rx_dbi - body_db - wall_db
    path = path_db(distance_m, mhz, place, tx_m, rx_m)
    got = fixed - path
    _, sd = PLACES[place]
    room = fixed - fade_db - sensitivity
    one = free_space_db(1.0, mhz)
    return {
        "eirp_dbm": eirp,
        "path_db": path,
        "received_dbm": got,
        "sensitivity_dbm": sensitivity,
        "margin_db": got - sensitivity,
        "range_m": reach_m(room, mhz, place, tx_m, rx_m),
        "reliable": reliable(got - sensitivity, sd),
        "free_space_range_m": 10 ** ((room - one) / 20),
    }
