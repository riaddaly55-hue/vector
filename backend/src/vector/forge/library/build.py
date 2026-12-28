"""CadQuery builders for library components, and a GLB writer (forge worker only).

Every builder returns a list of ``(sub_name, solid, material)``: one part can carry several
materials (a servo's case and its horn). Geometry follows the dimensions in
``vector.forge.library``; small cosmetic features (fillets, sockets, vents, chamfers) are
modelled so a render reads as the real part, while threads are shown as plain shanks.
"""

from __future__ import annotations

import functools
import json
import math
import struct
from typing import Any

from vector.forge.library import Component, get

Solid = Any
Piece = tuple[str, Solid, str]


def _cq() -> Any:
    import cadquery as cq

    return cq


def _fillet(wp: Any, sel: str, r: float) -> Any:
    try:
        return wp.edges(sel).fillet(r)
    except Exception:  # OpenCascade refuses some fillets on small features
        return wp


def _chamfer(wp: Any, sel: str, r: float) -> Any:
    try:
        return wp.edges(sel).chamfer(r)
    except Exception:
        return wp


def servo(c: Component) -> list[Piece]:
    cq = _cq()
    d = c.dims
    L, W, H = d["body_length"], d["body_width"], d["body_height"]
    tz, span, pitch, hd = d["tab_height"], d["tab_span"], d["mount_hole_pitch"], d["mount_hole_d"]
    sx = L / 2 - d["shaft_offset"]
    body = cq.Workplane("XY").box(L, W, H, centered=(True, True, False))
    body = _fillet(body, "|Z", min(1.2, W * 0.08))
    body = _fillet(body, ">Z", 0.8)
    tab = (
        cq.Workplane("XY", origin=(0, 0, tz))
        .box(span, W, 2.4, centered=(True, True, False))
        .faces(">Z")
        .workplane()
        .pushPoints([(-pitch / 2, 0), (pitch / 2, 0)])
        .hole(hd)
    )
    tab = _fillet(tab, "|Z", 1.0)
    # split line between case halves (a groove) and the gear tower around the output
    groove = (
        cq.Workplane("XY", origin=(0, 0, H * 0.22))
        .rect(L + 1, W + 1)
        .rect(L - 0.5, W - 0.5)
        .extrude(0.4)
    )
    case = body.union(tab).cut(groove)
    tower_r = min(W * 0.42, 6.5)
    tower = cq.Workplane("XY", origin=(sx, 0, H)).circle(tower_r).extrude(2.0)
    tower = _fillet(tower, ">Z", 0.5)
    spline = cq.Workplane("XY", origin=(sx, 0, H + 2.0)).polygon(20, tower_r * 0.55).extrude(2.0)
    case = case.union(tower).union(spline)
    horn_len = max(8.0, L * 0.45)
    horn = (
        cq.Workplane("XY", origin=(sx, 0, H + 4.0))
        .circle(tower_r * 0.62)
        .extrude(1.6)
        .union(
            cq.Workplane("XY", origin=(sx + horn_len / 2, 0, H + 4.0))
            .slot2D(horn_len, tower_r * 0.7)
            .extrude(1.6)
        )
    )
    horn = (
        horn.faces(">Z")
        .workplane()
        .pushPoints([(sx + horn_len * f - sx, 0) for f in (0.45, 0.7, 0.92)])
        .hole(1.0)
    )
    cable = cq.Workplane("YZ", origin=(-L / 2 - 3.0, 0, 3.0)).rect(3.6, 1.2).extrude(3.0)
    return [
        ("case", case.val(), "servo_black"),
        ("horn", horn.val(), "plastic_white"),
        ("cable", cable.val(), "rubber_black"),
    ]


def stepper(c: Component) -> list[Piece]:
    cq = _cq()
    d = c.dims
    a, L, bolt = d["face"], d["body_length"], d["bolt_spacing"]
    cap = min(8.0, L * 0.2)

    def block(z0: float, h: float, ch: float) -> Any:
        b = cq.Workplane("XY", origin=(0, 0, z0)).box(a, a, h, centered=(True, True, False))
        return _chamfer(b, "|Z", ch)

    rear = _fillet(block(0, cap, a * 0.1), "<Z", 1.0)
    stack = block(cap, L - 2 * cap, a * 0.14)
    # laminations: shallow grooves around the stack
    for i in range(1, 6):
        z = cap + (L - 2 * cap) * i / 6
        ring = (
            cq.Workplane("XY", origin=(0, 0, z))
            .rect(a + 2, a + 2)
            .rect(a - 0.6, a - 0.6)
            .extrude(0.35)
        )
        stack = stack.cut(ring)
    front = block(L - cap, cap, a * 0.1)
    front = (
        front.faces(">Z")
        .workplane()
        .pushPoints([(sx * bolt / 2, sy * bolt / 2) for sx in (-1, 1) for sy in (-1, 1)])
        .hole(3.0 if a < 50 else 5.0, 4.5)
    )
    front = _fillet(front, ">Z", 0.8)
    pilot = cq.Workplane("XY", origin=(0, 0, L)).circle(d["pilot_d"] / 2).extrude(d["pilot_h"])
    shaft = (
        cq.Workplane("XY", origin=(0, 0, L + d["pilot_h"]))
        .circle(d["shaft_d"] / 2)
        .extrude(d["shaft_length"])
    )
    flat = cq.Workplane("XY", origin=(d["shaft_d"] * 0.42, 0, L + d["pilot_h"] + 6)).box(
        d["shaft_d"], d["shaft_d"] * 1.2, d["shaft_length"], centered=(False, True, False)
    )
    shaft = _chamfer(shaft.cut(flat), ">Z", 0.3)
    plug = cq.Workplane("XY", origin=(0, -a / 2 - 2.5, cap * 0.5)).box(
        12.0, 5.0, cap * 0.9, centered=(True, True, False)
    )
    return [
        ("rear_cap", rear.val(), "aluminum_brushed"),
        ("stator", stack.val(), "motor_black"),
        ("front_cap", front.union(pilot).val(), "aluminum_brushed"),
        ("shaft", shaft.val(), "steel_polished"),
        ("plug", plug.val(), "plastic_white"),
    ]


def bldc(c: Component) -> list[Piece]:
    cq = _cq()
    d = c.dims
    D, h = d["bell_d"], d["height"]
    base = cq.Workplane("XY").circle(D * 0.42).extrude(3.0)
    base = base.faces(">Z").workplane().polarArray(D * 0.3, 45, 360, 4).hole(2.2)
    bell = cq.Workplane("XY", origin=(0, 0, 4.0)).circle(D / 2).circle(D / 2 - 1.2).extrude(h - 5.5)
    top = cq.Workplane("XY", origin=(0, 0, h - 1.5)).circle(D / 2).extrude(1.5)
    for i in range(6):
        ang = math.radians(i * 60)
        slot = (
            cq.Workplane("XY", origin=(math.cos(ang) * D * 0.3, math.sin(ang) * D * 0.3, h - 1.6))
            .slot2D(D * 0.22, D * 0.08, i * 60)
            .extrude(2.0)
        )
        top = top.cut(slot)
    bell = _fillet(bell.union(top), ">Z", 0.8)
    windings = cq.Workplane("XY", origin=(0, 0, 3.0)).polygon(12, D * 0.7).extrude(h - 6.0)
    shaft = cq.Workplane("XY", origin=(0, 0, h)).circle(d["shaft_d"] / 2).extrude(6.0)
    return [
        ("mount", base.val(), "anodized_dark"),
        ("bell", bell.val(), "anodized_orange"),
        ("windings", windings.val(), "copper"),
        ("shaft", shaft.val(), "steel_polished"),
    ]


def bearing(c: Component) -> list[Piece]:
    cq = _cq()
    d, D, B = c.dims["bore"], c.dims["outer_d"], c.dims["width"]
    t = (D - d) / 2
    outer = cq.Workplane("XY").circle(D / 2).circle(D / 2 - t * 0.3).extrude(B)
    inner = cq.Workplane("XY").circle(d / 2 + t * 0.3).circle(d / 2).extrude(B)
    outer, inner = (
        _fillet(outer, "%CIRCLE", min(0.3, B * 0.05)),
        _fillet(inner, "%CIRCLE", min(0.3, B * 0.05)),
    )
    seal = (
        cq.Workplane("XY", origin=(0, 0, B * 0.08))
        .circle(D / 2 - t * 0.3)
        .circle(d / 2 + t * 0.3)
        .extrude(B * 0.84)
    )
    return [
        ("outer", outer.val(), "steel_polished"),
        ("inner", inner.val(), "steel_polished"),
        ("seal", seal.val(), "rubber_black"),
    ]


def screw(c: Component, length: float | None = None) -> list[Piece]:
    cq = _cq()
    d = c.dims
    L = length or d["length"]
    head = cq.Workplane("XY").circle(d["head_d"] / 2).extrude(d["head_h"])
    head = _fillet(head, ">Z", d["head_h"] * 0.12)
    sock = (
        cq.Workplane("XY", origin=(0, 0, d["head_h"] * 0.4))
        .polygon(6, d["socket_s"] / math.cos(math.pi / 6))
        .extrude(d["head_h"])
    )
    head = head.cut(sock)
    shank = cq.Workplane("XY", origin=(0, 0, -L)).circle(d["d"] / 2).extrude(L)
    shank = _chamfer(shank, "<Z", d["pitch"] * 0.6)
    return [("screw", head.union(shank).val(), c.material)]


def nut(c: Component) -> list[Piece]:
    cq = _cq()
    s, m, dd = c.dims["s"], c.dims["m"], c.dims["d"]
    hexa = cq.Workplane("XY").polygon(6, s / math.cos(math.pi / 6)).extrude(m)
    cone = cq.Workplane("XY").circle(s * 0.5 + m * 0.25).extrude(m)
    cone = _chamfer(cone, "%CIRCLE", m * 0.24)
    body = hexa.intersect(cone).faces(">Z").workplane().hole(dd)
    return [("nut", body.val(), c.material)]


def washer(c: Component) -> list[Piece]:
    cq = _cq()
    w = cq.Workplane("XY").circle(c.dims["d2"] / 2).circle(c.dims["d1"] / 2).extrude(c.dims["h"])
    return [("washer", w.val(), c.material)]


def _holes(c: Component) -> list[tuple[float, float]]:
    out = []
    i = 1
    while f"hole{i}_x" in c.dims:
        out.append((c.dims[f"hole{i}_x"], c.dims[f"hole{i}_y"]))
        i += 1
    return out


# What stands on each board: name, material, then x, y, length, width and height (mm) from the
# board's corner. Main connectors and chips only, with approximate sizes and places typed from
# the boards' usual drawings; the outline and the mounting holes come from the catalogue.
_GPIO = 2.54
_ON_BOARD: dict[str, list[tuple[str, str, float, float, float, float, float]]] = {
    "arduino_uno": [
        ("usb_b", "steel_polished", -6.2, 32.0, 16.2, 12.0, 10.9),
        ("power_jack", "plastic_black", -1.8, 3.3, 14.2, 9.0, 11.0),
        ("mcu_dip28", "plastic_black", 29.5, 13.0, 35.6, 7.5, 4.6),
        ("usb_chip", "plastic_black", 17.5, 34.5, 5.0, 5.0, 0.9),
        ("crystal", "steel_polished", 13.0, 27.0, 11.0, 4.5, 3.5),
        ("header_digital_1", "plastic_black", 18.8, 49.4, 25.4, _GPIO, 8.5),
        ("header_digital_2", "plastic_black", 44.7, 49.4, 20.3, _GPIO, 8.5),
        ("header_power", "plastic_black", 27.9, 1.3, 20.3, _GPIO, 8.5),
        ("header_analog", "plastic_black", 50.8, 1.3, 15.2, _GPIO, 8.5),
        ("reset", "gold", 5.0, 46.5, 6.0, 6.0, 3.5),
    ],
    "arduino_nano": [
        ("usb_mini", "steel_polished", -1.5, 5.2, 9.2, 7.6, 3.9),
        ("mcu", "plastic_black", 19.0, 5.5, 7.0, 7.0, 1.0),
        ("reset", "gold", 28.5, 7.2, 3.6, 3.6, 2.0),
        ("header_1", "plastic_black", 3.5, 0.2, 38.1, 2.4, 2.5),
        ("header_2", "plastic_black", 3.5, 15.4, 38.1, 2.4, 2.5),
    ],
    "esp32_devkitc": [
        ("usb_micro", "steel_polished", -0.8, 10.2, 5.8, 7.5, 2.7),
        ("module", "pcb_black", 28.9, 4.95, 25.5, 18.0, 0.8),
        ("module_can", "steel_polished", 29.9, 6.05, 17.6, 15.8, 3.1),
        ("usb_chip", "plastic_black", 12.0, 11.5, 5.0, 5.0, 0.9),
        ("button_en", "gold", 3.0, 4.2, 4.0, 3.0, 2.0),
        ("button_boot", "gold", 3.0, 20.7, 4.0, 3.0, 2.0),
        ("header_1", "plastic_black", 3.0, 0.1, 48.3, _GPIO, 2.5),
        ("header_2", "plastic_black", 3.0, 25.26, 48.3, _GPIO, 2.5),
    ],
    "rpi4": [
        ("ethernet", "steel_polished", 66.0, 37.7, 21.3, 16.0, 13.5),
        ("usb_3", "steel_polished", 70.0, 20.4, 17.5, 13.2, 16.0),
        ("usb_2", "steel_polished", 70.0, 2.4, 17.5, 13.2, 16.0),
        ("soc", "steel_polished", 21.8, 25.0, 15.0, 15.0, 2.4),
        ("memory", "plastic_black", 40.5, 25.5, 10.0, 14.0, 1.0),
        ("usb_c", "steel_polished", 6.7, -1.3, 9.0, 7.4, 3.2),
        ("hdmi_0", "steel_polished", 22.8, -1.4, 6.5, 7.5, 3.0),
        ("hdmi_1", "steel_polished", 36.3, -1.4, 6.5, 7.5, 3.0),
        ("audio", "plastic_black", 50.3, -2.0, 7.0, 14.5, 6.0),
        ("gpio", "plastic_black", 7.1, 50.0, 50.8, 5.08, 2.5),
    ],
    "rpi_zero2w": [
        ("sip", "plastic_black", 20.0, 8.0, 15.0, 15.0, 1.2),
        ("radio_can", "steel_polished", 45.0, 11.5, 9.0, 9.0, 1.6),
        ("sd_slot", "steel_polished", 1.0, 9.0, 12.0, 13.0, 1.4),
        ("hdmi_mini", "steel_polished", 6.8, -0.7, 11.2, 7.5, 3.3),
        ("usb_micro", "steel_polished", 37.6, -1.0, 7.6, 5.6, 2.6),
        ("usb_power", "steel_polished", 50.2, -1.0, 7.6, 5.6, 2.6),
        ("gpio_pads", "gold", 7.1, 24.0, 50.8, 5.08, 0.05),
    ],
    "rpi_pico": [
        ("usb_micro", "steel_polished", -1.3, 6.7, 5.8, 7.6, 2.6),
        ("mcu", "plastic_black", 22.5, 7.0, 7.0, 7.0, 0.9),
        ("flash", "plastic_black", 33.0, 6.0, 5.0, 4.0, 0.8),
        ("button", "gold", 11.0, 12.5, 4.6, 3.6, 1.8),
        ("pads_1", "gold", 1.4, 0.0, 48.3, 1.6, 0.05),
        ("pads_2", "gold", 1.4, 19.4, 48.3, 1.6, 0.05),
    ],
}


def _populated(c: Component, pcb: Any) -> list[Piece]:
    cq = _cq()
    t = c.dims["pcb_t"]
    out: list[Piece] = [("pcb", pcb.val(), "pcb_black")]
    for name, look, x, y, dx, dy, dz in _ON_BOARD[c.id]:
        body = cq.Workplane("XY", origin=(x, y, t)).box(dx, dy, dz, centered=False)
        if dz > 0.6 and not name.startswith(("header", "gpio")):
            body = _fillet(body, "|Z", min(0.5, dy * 0.1))
        out.append((name, body.val(), look))
        rows = 2 if name == "gpio" else 1
        if (name.startswith("gpio") and dz > 0.6) or (
            name.startswith("header") and c.id != "arduino_uno"
        ):
            pins = (
                cq.Workplane("XY", origin=(x + 1.27, y + dy / rows / 2, t + dz))
                .rarray(_GPIO, _GPIO, int(dx / _GPIO + 0.01), rows, center=False)
                .rect(0.64, 0.64)
                .extrude(6.0)
            )
            out.append((name + "_pins", pins.val(), "gold"))
        elif name.startswith("header"):  # a socket strip: one hole per pin
            holes = (
                cq.Workplane("XY", origin=(x + 1.27, y + dy / 2, t + dz))
                .rarray(_GPIO, 1, int(dx / _GPIO + 0.01), 1, center=False)
                .rect(0.9, 0.9)
                .extrude(-6.0)
            )
            out[-1] = (name, body.cut(holes).val(), look)
    return out


def board(c: Component) -> list[Piece]:
    cq = _cq()
    L, W, t = c.dims["length"], c.dims["width"], c.dims["pcb_t"]
    pcb = cq.Workplane("XY").box(L, W, t, centered=False)
    pcb = _fillet(pcb, "|Z", min(3.0, W * 0.1))
    holes = _holes(c)
    if holes:
        pcb = pcb.faces(">Z").workplane(origin=(0, 0, t)).pushPoints(holes).hole(c.dims["hole_d"])
    if c.id in _ON_BOARD:
        return _populated(c, pcb)
    chip_s = min(W, L) * 0.28
    chip = cq.Workplane("XY", origin=(L * 0.45, W * 0.5, t)).box(
        chip_s, chip_s, 1.2, centered=(True, True, False)
    )
    chip = _chamfer(chip, ">Z", 0.3)
    usb = cq.Workplane("XY", origin=(0.8, W * 0.5, t)).box(
        9.0, 7.5, 3.2, centered=(False, True, False)
    )
    usb = _fillet(usb, "|X", 1.0)
    hdr_len = L * 0.7
    header = cq.Workplane("XY", origin=(L * 0.2, W - 3.6, t)).box(
        hdr_len, 2.54, 2.5, centered=False
    )
    pins = (
        cq.Workplane("XY", origin=(L * 0.2 + 1.27, W - 2.33, t + 2.5))
        .rarray(2.54, 1, int(hdr_len / 2.54), 1, center=False)
        .rect(0.64, 0.64)
        .extrude(6.0)
    )
    parts: list[Piece] = [
        ("pcb", pcb.val(), "pcb_black"),
        ("chip", chip.val(), "plastic_black"),
        ("usb", usb.val(), "steel_polished"),
        ("header", header.val(), "plastic_black"),
        ("pins", pins.val(), "gold"),
    ]
    return parts


def display(c: Component) -> list[Piece]:
    cq = _cq()
    d = c.dims
    pcb = _fillet(
        cq.Workplane("XY").box(d["length"], d["width"], d["pcb_t"], centered=False), "|Z", 1.0
    )
    pcb = (
        pcb.faces(">Z")
        .workplane(origin=(0, 0, d["pcb_t"]))
        .pushPoints(
            [
                (2.0, 2.0),
                (d["length"] - 2.0, 2.0),
                (2.0, d["width"] - 2.0),
                (d["length"] - 2.0, d["width"] - 2.0),
            ]
        )
        .hole(2.0)
    )
    pl, pw = d["active_length"] + 3.0, d["active_width"] + 4.0
    panel = cq.Workplane("XY", origin=(d["length"] / 2, d["width"] / 2, d["pcb_t"])).box(
        pl, pw, d["panel_t"], centered=(True, True, False)
    )
    active = cq.Workplane(
        "XY", origin=(d["length"] / 2, d["width"] / 2, d["pcb_t"] + d["panel_t"])
    ).box(d["active_length"], d["active_width"], 0.05, centered=(True, True, False))
    return [
        ("pcb", pcb.val(), "pcb_black"),
        ("panel", panel.val(), "display_glass"),
        ("active", active.val(), "emissive_amber"),
    ]


def cell(c: Component) -> list[Piece]:
    cq = _cq()
    dd, L = c.dims["d"], c.dims["length"]
    can = _fillet(cq.Workplane("XY").circle(dd / 2).extrude(L - 0.8), "%CIRCLE", 1.0)
    cap = cq.Workplane("XY", origin=(0, 0, L - 0.8)).circle(dd * 0.3).extrude(0.8)
    ring = (
        cq.Workplane("XY", origin=(0, 0, L - 1.2))
        .circle(dd / 2 + 0.05)
        .circle(dd / 2 - 0.4)
        .extrude(0.4)
    )
    return [("can", can.cut(ring).val(), c.material), ("cap", cap.val(), "steel_polished")]


def pack(c: Component) -> list[Piece]:
    cq = _cq()
    d = c.dims
    n, pitch = int(d["cells"]), d["pitch"]
    wrap = cq.Workplane("XY").box(d["length"], d["width"], d["height"], centered=False)
    wrap = _fillet(wrap, "|Z", d["cell_d"] * 0.45)
    wrap = _fillet(wrap, ">Z or <Z", 1.0)
    lead = cq.Workplane("XY", origin=(d["length"] * 0.5, d["width"] * 0.5, d["height"])).box(
        10.0, 4.0, 8.0, centered=(True, True, False)
    )
    tag = (
        cq.Workplane("XY", origin=(1.5 + pitch * 0.5, d["width"] * 0.5, d["height"] - 0.4))
        .rarray(pitch, 1, n, 1, center=False)
        .circle(d["cell_d"] * 0.25)
        .extrude(0.6)
    )
    return [
        ("wrap", wrap.val(), c.material),
        ("lead", lead.val(), "plastic_yellow"),
        ("tags", tag.val(), "steel_polished"),
    ]


def connector(c: Component) -> list[Piece]:
    cq = _cq()
    d = c.dims
    body = _fillet(
        cq.Workplane("XY").box(d["length"], d["width"], d["height"], centered=False),
        "|Z",
        min(0.6, d["width"] * 0.1),
    )
    n = int(d["pins"]) if d["pins"] <= 12 else 0
    if n:
        body = (
            body.faces(">Z")
            .workplane(origin=(0, 0, d["height"]))
            .rarray(d["pitch"], 1, n, 1)
            .rect(min(1.0, d["pitch"] * 0.45), min(1.0, d["width"] * 0.4))
            .cutBlind(-d["height"] * 0.7)
        )
    return [("body", body.val(), c.material)]


BUILDERS = {
    "servo": servo,
    "stepper": stepper,
    "bldc": bldc,
    "bearing": bearing,
    "screw": screw,
    "nut": nut,
    "washer": washer,
    "board": board,
    "display": display,
    "cell": cell,
    "pack": pack,
    "connector": connector,
}


@functools.lru_cache(maxsize=256)
def _build_cached(cid: str, overrides: tuple[tuple[str, float], ...]) -> tuple[Piece, ...]:
    return tuple(build(cid, **dict(overrides)))


def build_shared(cid: str, **overrides: float) -> tuple[Piece, ...]:
    """`build`, memoised per component and overrides: callers must not modify the solids
    (placing them with rotate/translate makes new solids)."""
    return _build_cached(cid, tuple(sorted((k, float(v)) for k, v in overrides.items())))


def build(cid: str, **overrides: float) -> list[Piece]:
    c = get(cid)
    fn = BUILDERS[c.family]
    if c.family == "screw" and "length" in overrides:
        length = float(overrides["length"])
        if not 2.0 <= length <= 200.0:
            raise ValueError("screw length must be 2-200 mm")
        return screw(c, length)
    return fn(c)


# ---------------------------------------------------------------- meshes and GLB


def face_mesh(
    shape: Any, tol: float = 0.05, ang: float = 0.2
) -> tuple[list[float], list[float], list[int]]:
    """Tessellate per B-rep face: shared vertices within a face (smooth fillets), split between
    faces (crisp edges). Returns flat positions, normals and indices (mm).

    The whole shape is meshed once (OpenCascade, in parallel; the same relative deflection and
    angle as a per-face mesh), then each face's triangulation is read and its smooth vertex
    normals are summed with numpy."""
    import numpy as np
    from OCP.BRep import BRep_Tool
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.BRepTools import BRepTools
    from OCP.TopAbs import TopAbs_REVERSED
    from OCP.TopLoc import TopLoc_Location

    # a kept shape may carry the mesh of another quality, which OpenCascade would reuse
    BRepTools.Clean_s(shape.wrapped)
    BRepMesh_IncrementalMesh(shape.wrapped, tol, True, ang, True)
    pos: list[tuple[float, float, float]] = []
    idx: list[tuple[int, int, int]] = []
    for face in shape.Faces():
        loc = TopLoc_Location()
        poly = BRep_Tool.Triangulation_s(face.wrapped, loc)
        if poly is None or not poly.NbTriangles():
            continue  # a face OpenCascade cannot mesh is skipped
        base = len(pos) - 1  # OpenCascade counts from 1
        nodes = range(1, poly.NbNodes() + 1)
        if loc.IsIdentity():
            pos += [poly.Node(i).Coord() for i in nodes]
        else:
            tr = loc.Transformation()
            pos += [poly.Node(i).Transformed(tr).Coord() for i in nodes]
        tris = [poly.Triangle(i).Get() for i in range(1, poly.NbTriangles() + 1)]
        if face.wrapped.Orientation() == TopAbs_REVERSED:
            idx += [(i + base, k + base, j + base) for i, j, k in tris]
        else:
            idx += [(i + base, j + base, k + base) for i, j, k in tris]
    if not pos:
        return [], [], []
    # faces share no vertices, so the normals of the whole shape are summed at once
    pts, tri = np.array(pos), np.array(idx)
    a, b, c = pts[tri[:, 0]], pts[tri[:, 1]], pts[tri[:, 2]]
    n = np.cross(b - a, c - a)
    acc = np.zeros_like(pts)
    for k in range(3):
        np.add.at(acc, tri[:, k], n)
    ln = np.linalg.norm(acc, axis=1)
    good = ln > 1e-12
    acc[good] /= ln[good, None]
    # a vertex used only by degenerate triangles has no normal; a zero normal would be
    # normalised to NaN in the shader (and blooms the whole frame black), so use +Z
    acc[~good] = (0.0, 0.0, 1.0)
    return pts.ravel().tolist(), acc.ravel().tolist(), tri.ravel().tolist()


def write_glb(path: str, nodes: list[dict[str, Any]], extras: dict[str, Any] | None = None) -> int:
    """Write a binary glTF 2.0 file. Each node: name, positions, normals, indices (mm, Z up),
    matrix (column-major 16 floats or None), extras (material preset, part id...).
    Returns the triangle count. Coordinates stay in mm and Z up; the viewer converts."""
    buf = bytearray()
    accessors: list[dict[str, Any]] = []
    views: list[dict[str, Any]] = []
    meshes: list[dict[str, Any]] = []
    gl_nodes: list[dict[str, Any]] = []
    tris = 0

    def add(data: bytes, target: int) -> int:
        while len(buf) % 4:
            buf.append(0)
        views.append(
            {"buffer": 0, "byteOffset": len(buf), "byteLength": len(data), "target": target}
        )
        buf.extend(data)
        return len(views) - 1

    for node in nodes:
        p, n, ix = node["positions"], node["normals"], node["indices"]
        if not ix:
            continue
        nv = len(p) // 3
        xs, ys, zs = p[0::3], p[1::3], p[2::3]
        pv = add(struct.pack(f"<{len(p)}f", *p), 34962)
        accessors.append(
            {
                "bufferView": pv,
                "componentType": 5126,
                "count": nv,
                "type": "VEC3",
                "min": [min(xs), min(ys), min(zs)],
                "max": [max(xs), max(ys), max(zs)],
            }
        )
        pa = len(accessors) - 1
        nvw = add(struct.pack(f"<{len(n)}f", *n), 34962)
        accessors.append({"bufferView": nvw, "componentType": 5126, "count": nv, "type": "VEC3"})
        na = len(accessors) - 1
        big = nv > 65535
        iv = add(struct.pack(f"<{len(ix)}{'I' if big else 'H'}", *ix), 34963)
        accessors.append(
            {
                "bufferView": iv,
                "componentType": 5125 if big else 5123,
                "count": len(ix),
                "type": "SCALAR",
            }
        )
        tris += len(ix) // 3
        meshes.append(
            {
                "name": node["name"],
                "primitives": [
                    {"attributes": {"POSITION": pa, "NORMAL": na}, "indices": len(accessors) - 1}
                ],
            }
        )
        gn: dict[str, Any] = {
            "name": node["name"],
            "mesh": len(meshes) - 1,
            "extras": node.get("extras", {}),
        }
        if node.get("matrix"):
            gn["matrix"] = node["matrix"]
        gl_nodes.append(gn)
    while len(buf) % 4:
        buf.append(0)
    doc: dict[str, Any] = {
        "asset": {"version": "2.0", "generator": "VECTOR forge (CadQuery/OpenCascade)"},
        "scene": 0,
        "scenes": [{"nodes": list(range(len(gl_nodes))), "extras": extras or {}}],
        "nodes": gl_nodes,
        "meshes": meshes,
        "accessors": accessors,
        "bufferViews": views,
        "buffers": [{"byteLength": len(buf)}],
    }
    js = json.dumps(doc, separators=(",", ":")).encode()
    js += b" " * ((4 - len(js) % 4) % 4)
    with open(path, "wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(js) + 8 + len(buf)))
        f.write(struct.pack("<II", len(js), 0x4E4F534A))
        f.write(js)
        f.write(struct.pack("<II", len(buf), 0x004E4942))
        f.write(bytes(buf))
    return tris
