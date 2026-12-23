"""Time of flight, LiDAR, ultrasonic and radar: range, noise, ambiguity and resolution."""

from __future__ import annotations

import math
from typing import Any

C0 = 299792458.0
KB = 1.380649e-23


# ---- continuous-wave time of flight


def cw_tof(
    freq_mhz: float, signal_e: float, ambient_e: float, contrast: float, read_e: float = 20.0
) -> dict[str, float]:
    """Four-phase CW time of flight (Lange & Seitz 2001). Electrons are summed over all four
    samples; ``contrast`` is amplitude over mean of the samples: each holds (S+A)/4 on average
    and swings by contrast·S/4, so the phase error is √(2(S+A)) / (contrast·S)."""
    f = freq_mhz * 1e6
    noise = math.sqrt(signal_e + ambient_e + 4 * read_e**2)
    sd = C0 / (4 * math.pi * f) * math.sqrt(2) * noise / (contrast * signal_e)
    return {"ambiguity_m": C0 / (2 * f), "sd_m": sd}


def unwrap_range(freqs_mhz: list[float]) -> float:
    """Unambiguous range with several modulation frequencies: that of their common divisor."""
    k = [round(f * 1000) for f in freqs_mhz]
    return C0 / (2 * math.gcd(*k) * 1000)


# ---- pulsed LiDAR


def lidar(
    peak_w: float,
    pulse_ns: float,
    aperture_mm: float,
    reflectance: float,
    range_m: float,
    wavelength_nm: float = 905.0,
    efficiency: float = 0.5,
    qe: float = 0.6,
    extinction_per_km: float = 0.1,
    sun_klux: float = 0.0,
    filter_nm: float = 20.0,
    fov_mrad: float = 2.0,
    bandwidth_mhz: float = 200.0,
    noise_e: float = 100.0,
) -> dict[str, float]:
    """Photons from a diffuse target larger than the beam (lidar range equation), the signal to
    noise ratio and the range error of one pulse. Sunlight: 0.65 W/m²nm at 905 nm for 100 klux,
    scaled to the wavelength only by the photon energy."""
    area = math.pi * (aperture_mm / 2000) ** 2
    joule = peak_w * pulse_ns * 1e-9
    air = math.exp(-2 * extinction_per_km * range_m / 1000)
    back = joule * reflectance * area / (math.pi * range_m**2) * efficiency * air
    photon = 6.62607015e-34 * C0 / (wavelength_nm * 1e-9)
    signal = back / photon * qe
    window = 1e-6 / bandwidth_mhz
    radiance = 0.65 * sun_klux / 100 * reflectance / math.pi
    solid = math.pi * (fov_mrad / 2000) ** 2
    ambient = radiance * filter_nm * area * solid * efficiency * window / photon * qe
    r = signal / math.sqrt(signal + ambient + noise_e**2)
    rise = 0.35 / (bandwidth_mhz * 1e6)
    return {
        "photoelectrons": signal,
        "ambient_electrons": ambient,
        "snr": r,
        "sd_m": C0 / 2 * rise / r,
        "resolution_m": C0 * pulse_ns * 1e-9 / 2,
    }


def lidar_range(limit_snr: float, **k: Any) -> float:
    """Largest range at which one pulse still reaches the signal to noise ratio."""
    lo, hi = 0.1, 1e5
    if lidar(range_m=lo, **k)["snr"] < limit_snr:
        return 0.0
    for _ in range(80):
        mid = math.sqrt(lo * hi)
        lo, hi = (mid, hi) if lidar(range_m=mid, **k)["snr"] >= limit_snr else (lo, mid)
    return lo


def scan_spacing(range_m: float, h_step_deg: float, v_step_deg: float) -> dict[str, float]:
    a, b = (2 * range_m * math.tan(math.radians(s) / 2) for s in (h_step_deg, v_step_deg))
    return {"across_m": a, "down_m": b, "points_per_m2": 1 / (a * b)}


# ---- ultrasonic


def sound_speed(t_c: float) -> float:
    """Dry air, ideal gas: 331.3 m/s at 0 °C."""
    return 331.3 * math.sqrt(1 + t_c / 273.15)


def absorption(
    freq_hz: float, t_c: float = 20.0, humidity: float = 50.0, kpa: float = 101.325
) -> float:
    """Atmospheric absorption of sound in dB/m (ISO 9613-1, equations 3 to 5 and B.3)."""
    t, tr, t01, pr = t_c + 273.15, 293.15, 273.16, 101.325
    psat = 10 ** (-6.8346 * (t01 / t) ** 1.261 + 4.6151)
    h = humidity * psat * pr / kpa
    p = kpa / pr
    fo = p * (24 + 4.04e4 * h * (0.02 + h) / (0.391 + h))
    fn = p * (t / tr) ** -0.5 * (9 + 280 * h * math.exp(-4.170 * ((t / tr) ** (-1 / 3) - 1)))
    f2 = freq_hz**2
    return float(
        8.686
        * f2
        * (
            1.84e-11 / p * (t / tr) ** 0.5
            + (t / tr) ** -2.5
            * (
                0.01275 * math.exp(-2239.1 / t) / (fo + f2 / fo)
                + 0.1068 * math.exp(-3352.0 / t) / (fn + f2 / fn)
            )
        )
    )


def ultrasonic(
    freq_khz: float,
    source_db: float,
    floor_db: float,
    range_m: float,
    target_db: float = 0.0,
    t_c: float = 20.0,
    humidity: float = 50.0,
    face_mm: float = 16.0,
) -> dict[str, float]:
    """Echo level by the sonar equation in air; ``source_db`` at 0.3 m as data sheets give it.
    A flat wall mirrors the source (one spreading loss over the double path)."""
    c = sound_speed(t_c)
    a = absorption(freq_khz * 1000, t_c, humidity)
    lam = c / (freq_khz * 1000)
    level = source_db - 20 * math.log10(2 * range_m / 0.3) - a * 2 * range_m + target_db
    s = min(1.0, 0.514 * lam / (face_mm / 1000))
    return {
        "echo_db": level,
        "margin_db": level - floor_db,
        "absorption_db_m": a,
        "sound_speed": c,
        "wavelength_mm": lam * 1000,
        "beam_deg": 2 * math.degrees(math.asin(s)),
        "error_per_k": range_m * 0.5 / (t_c + 273.15),
        "time_ms": 2 * range_m / c * 1000,
    }


# ---- radar


def radar(
    power_dbm: float,
    gain_tx_db: float,
    gain_rx_db: float,
    freq_ghz: float,
    rcs_m2: float,
    range_m: float,
    chirp_us: float,
    chirps: int,
    noise_figure_db: float = 12.0,
    loss_db: float = 3.0,
    t_k: float = 290.0,
) -> dict[str, float]:
    """FMCW radar equation (Richards): signal to noise ratio after coherent integration."""
    lam = C0 / (freq_ghz * 1e9)
    p = 10 ** ((power_dbm - 30) / 10)
    g = 10 ** ((gain_tx_db + gain_rx_db - loss_db) / 10)
    rx = p * g * lam**2 * rcs_m2 / ((4 * math.pi) ** 3 * range_m**4)
    t = chirp_us * 1e-6 * chirps
    n = KB * t_k * 10 ** (noise_figure_db / 10) / t
    return {"received_dbm": 10 * math.log10(rx) + 30, "snr_db": 10 * math.log10(rx / n)}


def radar_range(limit_db: float, **k: Any) -> float:
    at = radar(range_m=1.0, **k)["snr_db"]
    return float(10 ** ((at - limit_db) / 40))


def radar_resolution(
    freq_ghz: float,
    bandwidth_mhz: float,
    chirp_period_us: float,
    chirps: int,
    antennas: int,
    sample_mhz: float,
    slope_time_us: float,
) -> dict[str, float]:
    lam = C0 / (freq_ghz * 1e9)
    b = bandwidth_mhz * 1e6
    slope = b / (slope_time_us * 1e-6)
    return {
        "range_m": C0 / (2 * b),
        "max_range_m": sample_mhz * 1e6 * C0 / (2 * slope),
        "speed_mps": lam / (2 * chirps * chirp_period_us * 1e-6),
        "max_speed_mps": lam / (4 * chirp_period_us * 1e-6),
        "angle_deg": math.degrees(2 / antennas),
    }
