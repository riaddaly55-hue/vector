"""Components library (Directive #5 item C): catalogue size, standard dimensions, builders, GLB."""

from __future__ import annotations

import json
import struct

import pytest

from vector.forge import library as L


def test_the_catalogue_has_at_least_60_parts_across_the_required_families() -> None:
    assert len(L.CATALOGUE) >= 60
    for fam in (
        "servo",
        "stepper",
        "bldc",
        "bearing",
        "screw",
        "nut",
        "washer",
        "board",
        "display",
        "cell",
        "pack",
        "connector",
    ):
        assert any(c.family == fam for c in L.CATALOGUE.values()), fam
    for need in (
        "servo_sg90",
        "servo_mg90s",
        "servo_mg996r",
        "servo_sts3215",
        "nema14_34",
        "nema17_40",
        "nema23_56",
        "arduino_uno",
        "esp32_devkitc",
        "rpi4",
        "rpi_pico",
        "oled_096",
        "tft_28",
        "cell_18650",
        "cell_21700",
        "xt60_pcb",
        "usb_c_rcpt",
    ):
        assert need in L.CATALOGUE, need
    sizes = {c.id.split("_", 1)[1] for c in L.CATALOGUE.values() if c.family == "screw"}
    assert sizes == {"m2", "m2_5", "m3", "m4", "m5", "m6", "m8"}


def test_standard_dimensions_match_the_iso_tables() -> None:
    # ISO 4762 M3: dk 5.5, k 3, s 2.5; ISO 4032 M5: s 8, m 4.7; ISO 7089 M8: 8.4 / 16 / 1.6
    m3 = L.get("screw_m3").dims
    assert (m3["head_d"], m3["head_h"], m3["socket_s"]) == (5.5, 3.0, 2.5)
    assert (L.get("nut_m5").dims["s"], L.get("nut_m5").dims["m"]) == (8.0, 4.7)
    w8 = L.get("washer_m8").dims
    assert (w8["d1"], w8["d2"], w8["h"]) == (8.4, 16.0, 1.6)
    # ISO 15 boundary dimensions: 608 = 8x22x7, 6805 = 25x37x7
    assert tuple(L.get("bearing_608").dims.values()) == (8, 22, 7)
    assert tuple(L.get("bearing_6805").dims.values()) == (25, 37, 7)
    # NEMA 17 face 42.3 mm, bolt square 31 mm, 22 mm pilot, 5 mm shaft
    n17 = L.get("nema17_40").dims
    assert (n17["face"], n17["bolt_spacing"], n17["pilot_d"], n17["shaft_d"]) == (
        42.3,
        31.0,
        22.0,
        5.0,
    )
    # Raspberry Pi 4: 85 x 56 board, M2.5 holes on a 58 x 49 rectangle
    pi = L.get("rpi4").dims
    assert (pi["length"], pi["width"]) == (85.0, 56.0)
    assert (pi["hole2_x"] - pi["hole1_x"], pi["hole3_y"] - pi["hole1_y"]) == (58.0, 49.0)


def test_every_entry_names_a_source_and_has_mates() -> None:
    for c in L.CATALOGUE.values():
        row = c.public()
        assert row["source"]
        assert row["mates"], c.id
        assert row["mass_basis"] in ("datasheet", "computed from volume") or row[
            "mass_basis"
        ].startswith("steel at 7.85")


def test_search_filters_by_text_and_family() -> None:
    assert {r["id"] for r in L.search("mg996")} == {"servo_mg996r"}
    assert all(r["family"] == "bearing" for r in L.search(family="bearing"))
    with pytest.raises(KeyError):
        L.get("not-a-part")


def test_every_part_builds_a_valid_solid_and_a_readable_glb(tmp_path) -> None:
    pytest.importorskip("cadquery")
    from vector.forge.library import build as B

    nodes = []
    for cid in L.CATALOGUE:
        pieces = B.build(cid)
        assert pieces, cid
        for sub, shape, mat in pieces:
            assert shape.isValid(), (cid, sub)
            assert shape.Volume() > 0, (cid, sub)
            p, n, i = B.face_mesh(shape, 0.2, 0.5)
            assert i and len(p) == len(n)
            nodes.append(
                {
                    "name": f"{cid}/{sub}",
                    "positions": p,
                    "normals": n,
                    "indices": i,
                    "extras": {"material": mat},
                }
            )
    out = tmp_path / "lib.glb"
    tris = B.write_glb(str(out), nodes)
    assert tris > 10_000
    data = out.read_bytes()
    magic, version, length = struct.unpack("<III", data[:12])
    assert (magic, version, length) == (0x46546C67, 2, len(data))
    jlen = struct.unpack("<I", data[12:16])[0]
    doc = json.loads(data[20 : 20 + jlen])
    assert len(doc["nodes"]) == len(nodes)
    assert doc["nodes"][0]["extras"]["material"]


def test_screw_length_override_is_bounded() -> None:
    pytest.importorskip("cadquery")
    from vector.forge.library import build as B

    shape = B.build("screw_m4", length=20.0)[0][1]
    bb = shape.BoundingBox()
    assert bb.zlen == pytest.approx(20.0 + 4.0, abs=0.01)  # shank + ISO 4762 head height
    with pytest.raises(ValueError):
        B.build("screw_m4", length=500.0)
