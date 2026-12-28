"""Components library: parametric parts with datasheet dimensions (Directive #5 item C).

Pure data, importable in the server process: catalogue entries, dimensions, mass, material
preset, sources and mate frames. The CadQuery builders that turn an entry into a solid live in
``vector.forge.library.build`` and run only inside the sandboxed forge worker.

Units: millimetres, grams, Z up. Each entry names its source. ISO fasteners and rolling
bearings follow the standards' nominal dimensions; electronics and actuators follow the
manufacturers' published mechanical drawings (typical values; module outlines vary a little
between vendors, which the ``note`` says).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

SOURCES: dict[str, str] = {
    "iso4762": "ISO 4762:2004 hexagon socket head cap screws (nominal head d, height, socket)",
    "iso4032": "ISO 4032:2012 hexagon regular nuts style 1 (width across flats, height)",
    "iso7089": "ISO 7089:2000 plain washers, normal series (inner, outer diameter, thickness)",
    "iso15": "ISO 15:2017 radial bearings boundary dimensions (bore, outside diameter, width)",
    "nema": "NEMA ICS 16 frame sizes (face, bolt pattern, pilot, shaft); body lengths and "
    "masses from typical hybrid stepper datasheets",
    "towerpro": "TowerPro SG90 / MG90S / MG996R published mechanical drawings and specs",
    "feetech": "Feetech STS3215 serial bus servo published drawing and specs",
    "dsservo": "DS3218 and RDS3235 digital servos, published drawing and seller specs",
    "bldc": "typical outrunner BLDC class dimensions (stator size code; vendor drawings vary)",
    "arduino": "Arduino UNO R3 and Nano published board drawings",
    "espressif": "Espressif ESP32-DevKitC V4 board drawing",
    "rpi": "Raspberry Pi 4 Model B, Zero 2 W and Pico published mechanical drawings",
    "display": "typical module outlines for SSD1306 / SH1106 OLED and ST7735 / ILI9341 TFT "
    "breakout boards (vendor outlines vary by about 1 mm)",
    "cells": "IEC 61960 cell designations 18650 / 21700; typical cell datasheet diameter, "
    "length and mass",
    "connectors": "JST XH / PH datasheets, AMASS XT30 / XT60 drawings, USB Type-C receptacle "
    "specification outline, 2.54 mm pin headers",
}


@dataclass(frozen=True)
class Mate:
    """A named frame on a part: origin (mm) and axis (unit vector) in the part's own frame."""

    name: str
    origin: tuple[float, float, float]
    axis: tuple[float, float, float]


@dataclass(frozen=True)
class Component:
    id: str
    family: str
    name: str
    dims: dict[str, float]
    mass_g: float | None
    material: str
    source: str
    mates: tuple[Mate, ...] = ()
    specs: dict[str, Any] = field(default_factory=dict)
    note: str = ""
    params: tuple[str, ...] = ()  # dimensions the user may override (e.g. screw length)

    def public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "family": self.family,
            "name": self.name,
            "dims_mm": self.dims,
            "mass_g": self.mass_g if self.mass_g is not None else _STEEL_MASS_G.get(self.id),
            "mass_basis": "datasheet"
            if self.mass_g is not None
            else "steel at 7.85 g/cm³ times the solid's volume, at the listed length",
            "material": self.material,
            "source": SOURCES[self.source],
            "specs": self.specs,
            "note": self.note,
            "params": list(self.params),
            "mates": [{"name": m.name, "origin": m.origin, "axis": m.axis} for m in self.mates],
        }


Z = (0.0, 0.0, 1.0)


def _servo(
    cid: str,
    name: str,
    src: str,
    L: float,
    W: float,
    H: float,
    tab_span: float,
    tab_z: float,
    hole_pitch: float,
    hole_d: float,
    shaft_off: float,
    mass: float,
    torque_kgcm: float,
    speed_s60: float,
    voltage: str,
) -> Component:
    # body centred in X/Y, bottom at z=0; output shaft on top at x = L/2 - shaft_off
    shaft_x = L / 2 - shaft_off
    return Component(
        cid,
        "servo",
        name,
        {
            "body_length": L,
            "body_width": W,
            "body_height": H,
            "tab_span": tab_span,
            "tab_height": tab_z,
            "mount_hole_pitch": hole_pitch,
            "mount_hole_d": hole_d,
            "shaft_offset": shaft_off,
        },
        mass,
        "servo_black",
        src,
        (
            Mate("output", (shaft_x, 0.0, H + 4.0), Z),
            Mate("base", (0.0, 0.0, 0.0), Z),
            Mate("tab", (0.0, 0.0, tab_z), Z),
        ),
        {"stall_torque_kgcm": torque_kgcm, "speed_s_per_60deg": speed_s60, "voltage": voltage},
    )


def _nema(
    cid: str,
    frame: int,
    face: float,
    bolt: float,
    pilot: float,
    shaft: float,
    length: float,
    mass: float,
    holding_ncm: float,
    screw: str,
) -> Component:
    return Component(
        cid,
        "stepper",
        f"NEMA {frame} stepper, {length:g} mm body",
        {
            "face": face,
            "bolt_spacing": bolt,
            "pilot_d": pilot,
            "pilot_h": 2.0,
            "shaft_d": shaft,
            "shaft_length": 24.0 if frame < 23 else 21.0,
            "body_length": length,
        },
        mass,
        "motor_black",
        "nema",
        (
            Mate("face", (0.0, 0.0, length), Z),
            Mate("shaft", (0.0, 0.0, length + 2.0), Z),
            Mate("rear", (0.0, 0.0, 0.0), (0.0, 0.0, -1.0)),
        ),
        {"holding_torque_ncm": holding_ncm, "step_deg": 1.8, "mount_screw": screw},
    )


def _bldc(cid: str, name: str, d: float, h: float, shaft: float, mass: float, kv: int) -> Component:
    return Component(
        cid,
        "bldc",
        name,
        {"bell_d": d, "height": h, "shaft_d": shaft, "mount_pattern": d * 0.6},
        mass,
        "anodized_dark",
        "bldc",
        (Mate("base", (0.0, 0.0, 0.0), Z), Mate("bell", (0.0, 0.0, h), Z)),
        {"kv_rpm_per_v": kv},
        "class dimensions; check the chosen vendor's drawing",
    )


def _bearing(code: str, d: float, D: float, B: float, mass: float) -> Component:
    return Component(
        f"bearing_{code}",
        "bearing",
        f"Deep groove ball bearing {code}-2RS",
        {"bore": d, "outer_d": D, "width": B},
        mass,
        "steel_polished",
        "iso15",
        (Mate("bore", (0.0, 0.0, 0.0), Z), Mate("face", (0.0, 0.0, B), Z)),
        {"series": code},
    )


# Fastener masses (g) from the CAD solid's volume at 7.85 g/cm³, screws at their default length:
# the server lists them without a CAD engine; a test compares them with the solids.
_STEEL_MASS_G: dict[str, float] = {
    "screw_m2": 0.355,
    "nut_m2": 0.133,
    "washer_m2": 0.0373,
    "screw_m2_5": 0.653,
    "nut_m2_5": 0.26,
    "washer_m2_5": 0.0885,
    "screw_m3": 1.14,
    "nut_m3": 0.356,
    "washer_m3": 0.119,
    "screw_m4": 2.62,
    "nut_m4": 0.742,
    "washer_m4": 0.308,
    "screw_m5": 4.95,
    "nut_m5": 1.31,
    "washer_m5": 0.443,
    "screw_m6": 8.36,
    "nut_m6": 2.36,
    "washer_m6": 1.02,
    "screw_m8": 19.7,
    "nut_m8": 5.08,
    "washer_m8": 1.83,
}

_SCREW = {  # M: (head d, head k, socket s, pitch)
    "M2": (3.8, 2.0, 1.5, 0.4),
    "M2.5": (4.5, 2.5, 2.0, 0.45),
    "M3": (5.5, 3.0, 2.5, 0.5),
    "M4": (7.0, 4.0, 3.0, 0.7),
    "M5": (8.5, 5.0, 4.0, 0.8),
    "M6": (10.0, 6.0, 5.0, 1.0),
    "M8": (13.0, 8.0, 6.0, 1.25),
}
_NUT = {
    "M2": (4.0, 1.6),
    "M2.5": (5.0, 2.0),
    "M3": (5.5, 2.4),
    "M4": (7.0, 3.2),
    "M5": (8.0, 4.7),
    "M6": (10.0, 5.2),
    "M8": (13.0, 6.8),
}
_WASHER = {
    "M2": (2.2, 5.0, 0.3),
    "M2.5": (2.7, 6.0, 0.5),
    "M3": (3.2, 7.0, 0.5),
    "M4": (4.3, 9.0, 0.8),
    "M5": (5.3, 10.0, 1.0),
    "M6": (6.4, 12.0, 1.6),
    "M8": (8.4, 16.0, 1.6),
}


def _fasteners() -> list[Component]:
    out: list[Component] = []
    for m, (dk, k, s, p) in _SCREW.items():
        d = float(m[1:])
        key = m.lower().replace(".", "_")
        out.append(
            Component(
                f"screw_{key}",
                "screw",
                f"{m} socket head cap screw (ISO 4762)",
                {"d": d, "head_d": dk, "head_h": k, "socket_s": s, "pitch": p, "length": 4 * d},
                None,
                "steel_black_oxide",
                "iso4762",
                (
                    Mate("seat", (0.0, 0.0, 0.0), Z),
                    Mate("tip", (0.0, 0.0, -4 * d), (0.0, 0.0, -1.0)),
                ),
                {"thread": f"{m}x{p:g}"},
                "thread shown as a plain shank",
                ("length",),
            )
        )
        sw, mh = _NUT[m]
        out.append(
            Component(
                f"nut_{key}",
                "nut",
                f"{m} hex nut (ISO 4032)",
                {"d": d, "s": sw, "m": mh},
                None,
                "steel_zinc",
                "iso4032",
                (Mate("bottom", (0.0, 0.0, 0.0), Z), Mate("top", (0.0, 0.0, mh), Z)),
            )
        )
        d1, d2, h = _WASHER[m]
        out.append(
            Component(
                f"washer_{key}",
                "washer",
                f"{m} plain washer (ISO 7089)",
                {"d1": d1, "d2": d2, "h": h},
                None,
                "steel_zinc",
                "iso7089",
                (Mate("bottom", (0.0, 0.0, 0.0), Z), Mate("top", (0.0, 0.0, h), Z)),
            )
        )
    return out


def _board(
    cid: str,
    name: str,
    src: str,
    L: float,
    W: float,
    t: float,
    holes: list[tuple[float, float]],
    hole_d: float,
    mass: float,
    note: str = "outline, mounting holes and representative components",
) -> Component:
    dims: dict[str, float] = {"length": L, "width": W, "pcb_t": t, "hole_d": hole_d}
    for i, (x, y) in enumerate(holes):
        dims[f"hole{i + 1}_x"], dims[f"hole{i + 1}_y"] = x, y
    return Component(
        cid,
        "board",
        name,
        dims,
        mass,
        "pcb_green_dark",
        src,
        (Mate("bottom", (0.0, 0.0, 0.0), Z), Mate("top", (0.0, 0.0, t), Z)),
        {},
        note,
    )


def _display(
    cid: str, name: str, L: float, W: float, aL: float, aW: float, t: float, mass: float, kind: str
) -> Component:
    return Component(
        cid,
        "display",
        name,
        {
            "length": L,
            "width": W,
            "active_length": aL,
            "active_width": aW,
            "pcb_t": 1.6,
            "panel_t": t,
        },
        mass,
        "display_glass",
        "display",
        (Mate("back", (0.0, 0.0, 0.0), Z), Mate("front", (0.0, 0.0, 1.6 + t), Z)),
        {"type": kind},
        "module outline; vendors differ by about 1 mm",
    )


def _cell(cid: str, name: str, d: float, L: float, mass: float, mah: int) -> Component:
    return Component(
        cid,
        "cell",
        name,
        {"d": d, "length": L},
        mass,
        "cell_wrap",
        "cells",
        (Mate("negative", (0.0, 0.0, 0.0), (0.0, 0.0, -1.0)), Mate("positive", (0.0, 0.0, L), Z)),
        {"nominal_v": 3.6, "capacity_mah_typical": mah},
    )


def _pack(cid: str, name: str, cell: Component, series: int) -> Component:
    d, L = cell.dims["d"], cell.dims["length"]
    pitch = d + 0.6
    return Component(
        cid,
        "pack",
        name,
        {
            "cells": series,
            "cell_d": d,
            "cell_length": L,
            "pitch": pitch,
            "length": series * pitch + 3.0,
            "width": d + 3.0,
            "height": L + 4.0,
        },
        None if cell.mass_g is None else round(series * cell.mass_g * 1.12, 1),
        "pack_wrap",
        "cells",
        (Mate("bottom", (0.0, 0.0, 0.0), Z),),
        {"nominal_v": round(3.6 * series, 1), "configuration": f"{series}S1P"},
        "cells plus holder and wrap; mass = cells + 12 % (holder, nickel strip, wrap)",
    )


def _conn(
    cid: str, name: str, L: float, W: float, H: float, pitch: float, pins: int, mass: float | None
) -> Component:
    return Component(
        cid,
        "connector",
        name,
        {"length": L, "width": W, "height": H, "pitch": pitch, "pins": pins},
        mass,
        "plastic_white" if "JST" in name or "header" in name else "plastic_yellow",
        "connectors",
        (Mate("bottom", (0.0, 0.0, 0.0), Z),),
    )


def _catalogue() -> dict[str, Component]:
    parts: list[Component] = [
        _servo(
            "servo_sg90",
            "SG90 micro servo",
            "towerpro",
            22.2,
            11.8,
            22.7,
            32.2,
            15.9,
            27.5,
            2.0,
            5.9,
            9.0,
            1.8,
            0.10,
            "4.8-6 V",
        ),
        _servo(
            "servo_mg90s",
            "MG90S metal-gear micro servo",
            "towerpro",
            22.8,
            12.2,
            22.5,
            32.1,
            16.0,
            28.0,
            2.0,
            5.9,
            13.4,
            2.2,
            0.10,
            "4.8-6 V",
        ),
        _servo(
            "servo_mg996r",
            "MG996R standard servo",
            "towerpro",
            40.7,
            19.7,
            37.0,
            54.0,
            27.0,
            49.5,
            4.5,
            10.0,
            55.0,
            11.0,
            0.17,
            "4.8-7.2 V",
        ),
        _servo(
            "servo_ds3218",
            "DS3218 20 kg digital servo",
            "dsservo",
            40.0,
            20.0,
            40.5,
            54.5,
            28.0,
            49.5,
            4.6,
            10.0,
            60.0,
            20.0,
            0.16,
            "4.8-6.8 V",
        ),
        # same case as the DS3218; sellers give 29 kg·cm at 5 V to 35 kg·cm at 7.4 V: the lowest
        _servo(
            "servo_rds3235",
            "RDS3235 35 kg class digital servo, 29 kg·cm at 5 V",
            "dsservo",
            40.0,
            20.0,
            40.5,
            54.5,
            28.0,
            49.5,
            4.6,
            10.0,
            60.0,
            29.0,
            0.16,
            "4.8-7.4 V",
        ),
        _servo(
            "servo_sts3215",
            "STS3215 serial bus servo",
            "feetech",
            45.2,
            24.7,
            35.0,
            45.2,
            35.0,
            36.0,
            2.5,
            11.5,
            55.0,
            19.5,
            0.22,
            "6-7.4 V, half-duplex UART bus",
        ),
        _nema("nema14_28", 14, 35.2, 26.0, 22.0, 5.0, 28.0, 140.0, 12.0, "M3"),
        _nema("nema14_34", 14, 35.2, 26.0, 22.0, 5.0, 34.0, 180.0, 18.0, "M3"),
        _nema("nema17_34", 17, 42.3, 31.0, 22.0, 5.0, 34.0, 220.0, 28.0, "M3"),
        _nema("nema17_40", 17, 42.3, 31.0, 22.0, 5.0, 40.0, 280.0, 42.0, "M3"),
        _nema("nema17_48", 17, 42.3, 31.0, 22.0, 5.0, 48.0, 360.0, 55.0, "M3"),
        _nema("nema23_56", 23, 57.2, 47.14, 38.1, 6.35, 56.0, 700.0, 126.0, "M5"),
        _nema("nema23_76", 23, 57.2, 47.14, 38.1, 6.35, 76.0, 1000.0, 189.0, "M5"),
        _bldc("bldc_2204", "2204 outrunner BLDC", 27.9, 18.5, 3.0, 26.0, 2300),
        _bldc("bldc_2212", "2212 outrunner BLDC", 27.9, 26.0, 3.17, 52.0, 920),
        _bldc("bldc_gm4108", "4108 gimbal BLDC (hollow shaft)", 46.0, 25.6, 6.0, 120.0, 90),
    ]
    for code, d, D, B, g in [
        ("623", 3, 10, 4, 1.7),
        ("624", 4, 13, 5, 3.1),
        ("625", 5, 16, 5, 4.8),
        ("626", 6, 19, 6, 8.2),
        ("608", 8, 22, 7, 12.0),
        ("6000", 10, 26, 8, 19.0),
        ("6001", 12, 28, 8, 22.0),
        ("6200", 10, 30, 9, 32.0),
        ("6800", 10, 19, 5, 5.5),
        ("6801", 12, 21, 5, 6.3),
        ("6802", 15, 24, 5, 7.4),
        ("6803", 17, 26, 5, 7.8),
        ("6804", 20, 32, 7, 18.0),
        ("6805", 25, 37, 7, 22.0),
        ("6806", 30, 42, 7, 26.0),
    ]:
        parts.append(_bearing(code, d, D, B, g))
    parts += _fasteners()
    parts += [
        _board(
            "arduino_uno",
            "Arduino UNO R3",
            "arduino",
            68.6,
            53.4,
            1.6,
            [(14.0, 2.5), (15.3, 50.7), (66.1, 7.6), (66.1, 35.5)],
            3.2,
            25.0,
        ),
        _board(
            "arduino_nano",
            "Arduino Nano",
            "arduino",
            45.0,
            18.0,
            1.6,
            [(1.5, 1.5), (43.5, 1.5), (1.5, 16.5), (43.5, 16.5)],
            1.7,
            7.0,
        ),
        _board(
            "esp32_devkitc",
            "ESP32-DevKitC V4",
            "espressif",
            54.4,
            27.9,
            1.6,
            [],
            0.0,
            9.0,
            "outline and representative components; the board has no mounting holes",
        ),
        _board(
            "rpi4",
            "Raspberry Pi 4 Model B",
            "rpi",
            85.0,
            56.0,
            1.4,
            [(3.5, 3.5), (61.5, 3.5), (3.5, 52.5), (61.5, 52.5)],
            2.7,
            46.0,
        ),
        _board(
            "rpi_zero2w",
            "Raspberry Pi Zero 2 W",
            "rpi",
            65.0,
            30.0,
            1.4,
            [(3.5, 3.5), (61.5, 3.5), (3.5, 26.5), (61.5, 26.5)],
            2.7,
            10.0,
        ),
        _board(
            "rpi_pico",
            "Raspberry Pi Pico",
            "rpi",
            51.0,
            21.0,
            1.0,
            [(2.0, 4.8), (49.0, 4.8), (2.0, 16.2), (49.0, 16.2)],
            2.1,
            3.0,
        ),
        _display(
            "oled_096",
            "0.96 in SSD1306 OLED module (128x64)",
            27.3,
            27.8,
            21.7,
            10.9,
            1.4,
            2.5,
            "OLED, I2C",
        ),
        _display(
            "oled_130",
            "1.3 in SH1106 OLED module (128x64)",
            35.4,
            33.5,
            29.4,
            14.7,
            1.5,
            4.0,
            "OLED, I2C/SPI",
        ),
        _display(
            "tft_18",
            "1.8 in ST7735 TFT module (128x160)",
            34.0,
            56.0,
            28.0,
            35.0,
            2.4,
            9.0,
            "TFT, SPI",
        ),
        _display(
            "tft_28",
            "2.8 in ILI9341 TFT module (240x320)",
            86.0,
            50.0,
            57.6,
            43.2,
            3.5,
            32.0,
            "TFT, SPI, resistive touch",
        ),
    ]
    c18 = _cell("cell_18650", "18650 Li-ion cell", 18.4, 65.2, 46.0, 3000)
    c21 = _cell("cell_21700", "21700 Li-ion cell", 21.2, 70.2, 68.0, 4800)
    parts += [
        c18,
        c21,
        _pack("pack_2s_18650", "2S1P 18650 pack", c18, 2),
        _pack("pack_3s_18650", "3S1P 18650 pack", c18, 3),
        _pack("pack_4s_21700", "4S1P 21700 pack", c21, 4),
        _conn("jst_xh_2", "JST XH 2-pin header", 7.5, 5.75, 7.0, 2.5, 2, 0.3),
        _conn("jst_xh_3", "JST XH 3-pin header", 10.0, 5.75, 7.0, 2.5, 3, 0.4),
        _conn("jst_xh_4", "JST XH 4-pin header", 12.5, 5.75, 7.0, 2.5, 4, 0.5),
        _conn("jst_ph_2", "JST PH 2-pin header", 6.0, 4.5, 6.0, 2.0, 2, 0.2),
        _conn("xt30_pcb", "XT30 connector", 10.2, 5.2, 13.0, 5.0, 2, 1.0),
        _conn("xt60_pcb", "XT60 connector", 15.8, 8.2, 16.0, 7.2, 2, 3.0),
        _conn("usb_c_rcpt", "USB Type-C receptacle", 8.94, 7.35, 3.26, 0.5, 24, 0.6),
        _conn("header_1x8", "2.54 mm pin header 1x8", 20.32, 2.54, 8.5, 2.54, 8, 0.6),
    ]
    out: dict[str, Component] = {}
    for p in parts:
        if p.id in out:
            raise ValueError(f"duplicate component id {p.id}")
        out[p.id] = p
    return out


CATALOGUE: dict[str, Component] = _catalogue()
FAMILIES: tuple[str, ...] = tuple(sorted({c.family for c in CATALOGUE.values()}))


def get(cid: str) -> Component:
    try:
        return CATALOGUE[cid]
    except KeyError:
        raise KeyError(f"unknown component {cid[:40]!r}") from None


def search(text: str = "", family: str | None = None) -> list[dict[str, Any]]:
    t = text.lower().strip()
    rows = [
        c.public()
        for c in CATALOGUE.values()
        if (family is None or c.family == family)
        and (not t or t in c.id or t in c.name.lower() or t in c.family)
    ]
    return rows
