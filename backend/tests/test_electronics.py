"""Circuits, boards and firmware (Directive #4, capability 8): textbook circuits against closed
forms, files read back, programs run on a simulated chip."""

from __future__ import annotations

import importlib.util
import math
import shutil
import struct
import subprocess
import zipfile
from ctypes.util import find_library
from pathlib import Path
from typing import Any

import pytest

from vector.electronics import board as B
from vector.electronics import circuit as C
from vector.electronics.firmware import FirmwareSpec, Twin, crc16, frames, source

HAS_NUMPY = importlib.util.find_spec("numpy") and importlib.util.find_spec("shapely")
needs_spice = pytest.mark.skipif(
    not (HAS_NUMPY and shutil.which("ngspice")), reason="ngspice not installed"
)
needs_chip = pytest.mark.skipif(
    not (HAS_NUMPY and shutil.which("avr-gcc") and find_library("simavr")),
    reason="no simulated chip",
)

RC = "V1 in 0 step 0 5 0.1m\nR1 in out 1k\nC1 out 0 100n"
LED = "V1 in 0 5\nR1 in a 180\nD1 a 0 led_red"
STAGE = """V1 vcc 0 12
V2 in 0 sine 0.01 1k
C1 in b 10u
R1 vcc b 82k
R2 b 0 15k
R3 vcc c 4.7k
R4 e 0 1k
C3 e 0 100u
Q1 c b e 2N3904
C2 c out 10u
R5 out 0 100k"""
SWITCH = """V1 v 0 12
V2 g 0 pulse 0 5 20k 0.5
R3 g 0 10k
R1 v d 33 5
D1 d v MBR1045
M1 d g 0 nmos_logic
C1 v 0 100u 25"""


def _run(tool: str, args: dict[str, Any], folder: Path, monkeypatch: Any) -> dict[str, Any]:
    from vector.forge.catalog import OPERATIONS, JobContext

    def solver(name: str, argv: list[str], timeout: float, stdin: str | None = None) -> str:
        done = subprocess.run(  # noqa: S603 - a fixed name
            [name, *argv], capture_output=True, text=True, timeout=timeout
        )
        assert done.returncode == 0, done.stderr[-500:]
        return done.stdout

    monkeypatch.chdir(folder)
    return dict(OPERATIONS[tool].run(args, JobContext(".", 60, solver)))


def _circuit(folder: Path, monkeypatch: Any, text: str, **more: Any) -> dict[str, Any]:
    return _run("circuit.run", {"circuit": {"circuit": text, **more}}, folder, monkeypatch)


# ---- circuits


def test_values_and_lines_are_read_or_refused() -> None:
    assert [C.number(t) for t in ("4.7k", "100n", "2M", "2meg", "3m", "10uH")] == pytest.approx(
        [4700, 1e-7, 2e6, 2e6, 3e-3, 1e-5]
    )
    for bad in ("R1 a b", "X1 a b 1k", "R1 a b 1k; R1 a c 1k", "D1 a 0 nosuch", "R1 a b -5",
                "V1 a 0 `id`", "R1 a b 1k\n.include /etc/passwd"):  # fmt: skip
        with pytest.raises(C.CircuitError):
            C.parse(bad)


def test_wiring_faults_are_found_before_the_simulation() -> None:
    def stops(text: str) -> set[str]:
        return {r["rule"] for r in C.rules(C.parse(text)) if r["stops"]}

    assert stops(RC) == set()
    assert "no_ground" in stops("V1 a b 5\nR1 a b 1k")
    assert "source_loop" in stops("V1 a 0 5\nV2 a 0 3\nR1 a 0 1k")
    assert "floating" in stops("V1 in 0 12\nC1 in a 1u\nC2 a 0 1u")


def test_no_text_of_the_request_reaches_the_deck() -> None:
    deck, _, _ = C.deck(C.parse("Vevil sneaky 0 5\nRnasty sneaky 0 1k"), C.Run("dc"))
    assert "sneaky" not in deck and "evil" not in deck.lower() and "nasty" not in deck.lower()


@needs_spice
def test_rc_step_and_corner_follow_the_closed_form(tmp_path: Path, monkeypatch: Any) -> None:
    got = _circuit(tmp_path, monkeypatch, RC)
    assert got["verified"] and got["settled"]
    t, v = got["course"]["near_t"], got["course"]["near"]["out"]
    for i in (0, 200, 400):
        assert v[i] == pytest.approx(5 * (1 - math.exp(-(t[i] - 1e-4) / 1e-4)), abs=0.01)
    ac = _circuit(tmp_path, monkeypatch, RC, analysis="frequency")
    assert ac["high_edge_hz"] == pytest.approx(1 / (2 * math.pi * 1e-4), rel=1e-3)
    assert {c["name"] for c in ac["checks"]} == {"second_solver", "fine_enough"} and ac["verified"]


@needs_spice
def test_a_converter_gives_its_duty_and_the_second_solver_agrees(
    tmp_path: Path, monkeypatch: Any
) -> None:
    text = ("V1 in 0 12\nS1 in sw 100k 0.5 ron=0.001\nL1 sw out 47u 5\nC1 out 0 47u 16\n"
            "R1 out 0 4 20\nR2 sw 0 0.5 200")  # fmt: skip
    got = _circuit(tmp_path, monkeypatch, text, end_s=0.004)
    assert got["settled"]
    names = {c["name"]: c["status"] for c in got["checks"]}
    assert names["second_solver"] == names["fine_enough"] == names["balance"] == "passed"
    m = got["measured"]
    mean_i = m["mean"] / 4
    # volt-seconds of the coil: on: 12 V less 20 mΩ, off: the coil current through 0.5 Ω
    assert 0.5 * 12 - 0.5 * 0.5 * mean_i == pytest.approx(m["mean"], rel=0.02)


@needs_spice
def test_two_rates_are_measured_over_the_time_both_repeat(tmp_path: Path, monkeypatch: Any) -> None:
    """1000 and 1100 Hz repeat together every 10 ms, and swing by the sum of both there."""
    text = "V1 a 0 sine 1 {}\nV2 b 0 sine 1 {}\nR1 a out 1k\nR2 b out 1k\nR3 out 0 1k"
    got = _circuit(tmp_path, monkeypatch, text.format(1000, 1100), output="out", end_s=0.04)
    assert got["settled"] and got["measured"]["ripple"] == pytest.approx(4 / 3, rel=0.02)
    assert got["measured"]["ripple"] <= 4 / 3 * 1.001
    odd = _circuit(tmp_path, monkeypatch, text.format(1000, 1414.2), output="out", end_s=0.04)
    assert not odd["settled"]


BUCK = ("V1 in 0 12\nS1 in sw 200k 0.5\nD1 0 sw 1N5819\nL1 sw out 47u\n"
        "C1 out 0 100u\nR1 out 0 {} 60")  # fmt: skip


@needs_spice
@pytest.mark.parametrize(("ohm", "end_s"), [(6, 0.004), (1, 0.003), (6, None)])
def test_ripple_is_that_of_one_period(tmp_path: Path, monkeypatch: Any, ohm: float,
                                      end_s: float | None) -> None:  # fmt: skip
    """The start-up swing that still dies away is no ripple."""
    got = _circuit(tmp_path, monkeypatch, BUCK.format(ohm), output="out",
                   **({"end_s": end_s} if end_s else {}))  # fmt: skip
    m = got["measured"]
    duty = (m["mean"] + 0.35) / (12 + 0.35)
    di = (m["mean"] + 0.35) * (1 - duty) / 47e-6 / 200e3
    assert m["ripple"] == pytest.approx(di / (8 * 100e-6 * 200e3), rel=0.12)
    if end_s == 0.004:
        assert not got["settled"]


@needs_spice
@pytest.mark.parametrize("ohm", [10, 2, 0.2])
def test_a_sharp_resonance_is_found(tmp_path: Path, monkeypatch: Any, ohm: float) -> None:
    got = _circuit(tmp_path, monkeypatch, f"V1 in 0 0\nR1 in a {ohm}\nL1 a out 1m\nC1 out 0 100n",
                   analysis="frequency", output="out")  # fmt: skip
    q = math.sqrt(1e-3 / 100e-9) / ohm
    peak = q / math.sqrt(1 - 1 / (4 * q * q))
    assert got["verified"], got["checks"]
    assert got["gain_most_db"] == pytest.approx(20 * math.log10(peak), abs=0.02)
    f0 = 1 / (2 * math.pi * math.sqrt(1e-3 * 100e-9))
    width = got["high_edge_hz"] - got["low_edge_hz"]
    # exact edges of |H|^2 = peak^2 / 2
    a, b = 2 - 1 / q**2, 1 - 2 / peak**2
    hi, lo = (math.sqrt((a + s * math.sqrt(a * a - 4 * b)) / 2) for s in (1, -1))
    assert width == pytest.approx(f0 * (hi - lo), rel=0.01)


@needs_spice
def test_overloaded_parts_and_unsettled_runs_are_said(tmp_path: Path, monkeypatch: Any) -> None:
    hot = _circuit(tmp_path, monkeypatch, "V1 in 0 5\nR1 in a 10\nD1 a 0 led_red", analysis="dc")
    said = next(c for c in hot["checks"] if c["name"] == "within_limits")
    assert said["status"] == "failed" and "D1" in said["detail"] and "R1" in said["detail"]
    short = _circuit(tmp_path, monkeypatch, RC.replace("0.1m", "0.01m"), end_s=1e-4)
    assert not short["settled"]


@needs_spice
def test_amplifier_and_rectifier_against_hand_formulas(tmp_path: Path, monkeypatch: Any) -> None:
    amp = _circuit(tmp_path, monkeypatch, "V1 in 0 0\nR1 in m 1k\nR2 m out 10k\n"
                   "U1 out 0 m opamp gbw=1M", analysis="frequency", high_hz=1e7)  # fmt: skip
    assert amp["gain_low_db"] == pytest.approx(20, abs=0.01)
    assert amp["high_edge_hz"] == pytest.approx(1e6 / 11, rel=0.02)
    rect = _circuit(tmp_path, monkeypatch, "V1 a b sine 17 50\nD1 a p 1N4007\nD2 b p 1N4007\n"
                    "D3 0 a 1N4007\nD4 0 b 1N4007\nC1 p 0 470u 35\nR1 p 0 100 5")  # fmt: skip
    m = rect["measured"]
    # the usual estimate I / (2 f C) is an upper bound: charging takes part of the time
    assert 0.7 * m["mean"] / 100 / (2 * 50 * 470e-6) < m["ripple"] < m["mean"] / 4.7


# ---- boards


def test_gerber_and_drill_files_read_back_as_written() -> None:
    pytest.importorskip("shapely")
    c = B.Copper(pads=[(5, 5, 2, 1, False), (10, 5, 1.7, 1.7, True)],
                 lines=[([(5, 5), (10, 5)], 0.4)],
                 areas=[([(0, 0), (4, 0), (4, 4), (0, 4)], [[(1, 1), (2, 1), (2, 2), (1, 2)]])])  # fmt: skip
    got = B.read_gerber(B.gerber(c, "x"))
    trace = 5 * 0.4 - 0.4 - 0.85 * 0.4  # between the pads, nearly
    want = 2 + math.pi * 0.85**2 + trace + 15
    assert got.area == pytest.approx(want, abs=0.02)
    holes = [(1.0, 2.0, 0.3), (3.5, 2.25, 1.1)]
    assert sorted(B.read_drill(B.drill(holes))) == holes
    with pytest.raises(ValueError):
        B.read_gerber("%AMTHING*%")


def test_trace_width_by_ipc_2221() -> None:
    # the usual table value: 1 A, 10 K, 1 oz outside: about 0.3 mm; 3 A: about 1.37 mm
    assert B.trace_width(1.0) == pytest.approx(0.30, abs=0.01)
    assert B.trace_width(3.0) == pytest.approx(1.37, abs=0.03)


@needs_spice
@pytest.mark.parametrize("text", [LED, STAGE, SWITCH], ids=["led", "stage", "switch"])
def test_boards_pass_every_check_in_the_finished_files(
    text: str, tmp_path: Path, monkeypatch: Any
) -> None:
    got = _run("circuit.board", {"board": {"circuit": text}}, tmp_path, monkeypatch)
    assert got["verified"], [c for c in got["checks"] if c["status"] != "passed"]
    assert got["missing"] == []
    with zipfile.ZipFile(tmp_path / "gerbers.zip") as z:
        assert len(z.namelist()) == 8


@pytest.mark.parametrize("turn", [0, 1, 2, 3])
def test_a_printed_mark_stands_at_its_own_pin(turn: int) -> None:
    for foot, pin, sign in ((B.LED, "K", "|"), (B.CAN, "2", "+"), (B.SOIC, "1", ".")):
        it = B.Item("X", foot, {}, x=20, y=20, turn=turn, marks={pin: sign})
        far = {}
        lines = it.signs()
        x = sum(p[0] for ln in lines for p in ln[:4]) / sum(len(ln[:4]) for ln in lines)
        y = sum(p[1] for ln in lines for p in ln[:4]) / sum(len(ln[:4]) for ln in lines)
        for p, a, b, w, h in it.pads():
            far[p.pin] = math.dist((x, y), (a, b))
            clear = max(abs(x - a) - w / 2, abs(y - b) - h / 2)
            assert clear > 0.2  # not on copper
        assert min(far, key=lambda k: far[k]) == pin


def test_short_ground_traces_give_their_heat_to_the_area() -> None:
    # by hand: 4.47 A in 1.2 x 0.035 mm, 1.5 mm long
    j = 4.47 / (1.2e-3 * 35e-6)
    assert B.stub_rise(4.47, 1.2, 1.5) == pytest.approx(2.1e-8 * j**2 * 1.5e-3**2 / 770, rel=1e-6)


@needs_spice
def test_a_cut_trace_and_a_bridge_are_noticed(tmp_path: Path, monkeypatch: Any) -> None:
    from vector.forge.ops import board as op

    real = op._files

    def broken(r: Any) -> Any:
        _, pour = real(r)
        net = next(n for n in r.lines if n != "0")
        layer, points, width = r.lines[net][0]
        r.lines[net][0] = layer, points[:1] * 2, width  # one trace is gone
        cut, _ = real(r)
        r.lines[net][0] = layer, points, width
        return cut, pour

    monkeypatch.setattr(op, "_files", broken)
    got = _run("circuit.board", {"board": {"circuit": LED}}, tmp_path, monkeypatch)
    assert next(c for c in got["checks"] if c["name"] == "connected")["status"] == "failed"

    def bridged(r: Any) -> Any:
        files, pour = real(r)
        pads = [(x, y) for i in r.items for p, x, y, _, _ in i.pads() if i.name == "V1"]
        ink = "\n".join(f"X{round(x * 1e6)}Y{round(y * 1e6)}D0{n}*"
                        for n, (x, y) in zip((2, 1), pads, strict=True))  # fmt: skip
        top = files["board-F_Cu.gbr"].replace("M02*", f"D10*\n{ink}\nM02*")
        files["board-F_Cu.gbr"] = top.replace("%ADD10", "%ADD10C,0.300000*%\n%ADD99", 1)
        return files, pour

    monkeypatch.setattr(op, "_files", bridged)
    got = _run("circuit.board", {"board": {"circuit": LED}}, tmp_path, monkeypatch)
    assert next(c for c in got["checks"] if c["name"] == "no_shorts")["status"] == "failed"


# ---- firmware


def test_frames_are_found_between_stray_bytes_and_bad_ones_dropped() -> None:
    def frame(n: int, value: float) -> bytes:
        body = struct.pack("<BBfH", n, 0, value, 5025)
        return b"\xaa\x55" + body + struct.pack("<H", crc16(body))

    assert crc16(b"123456789") == 0x29B1  # published value of CRC-16/CCITT-FALSE
    torn = bytearray(frame(2, 7.0))
    torn[5] ^= 1
    got, lost = frames(b"\xaa" + frame(1, 2.5) + bytes(torn) + b"\xaa\x55" + frame(3, -1.0))
    assert got == [(1, 0, 2.5, 50.25), (3, 0, -1.0, 50.25)] and lost == 1 + 12 + 2


def test_the_program_and_its_reference_come_from_one_specification() -> None:
    s = FirmwareSpec()
    assert "wdt" in source(s)
    assert 0 <= Twin(s).step(400) <= 100
    with pytest.raises(ValueError, match="outside"):
        FirmwareSpec(target=9000)


@needs_chip
@pytest.mark.parametrize(
    "spec",
    [
        {},
        {"mode": "switch", "target": 60, "band": 2, "zero_v": 0.5, "per_volt": 100, "gain": 0.8,
         "rest": 20, "tau_s": 1.0, "push": -5, "sample_hz": 50, "pwm_hz": 100, "run_s": 5},
        {"mode": "monitor", "run_s": 0.5},
    ],
    ids=["pid", "switch", "monitor"],
)  # fmt: skip
def test_programs_run_on_the_simulated_chip(
    spec: dict[str, Any], tmp_path: Path, monkeypatch: Any
) -> None:
    got = _run("firmware.build", {"firmware": spec}, tmp_path, monkeypatch)
    assert got["verified"], [c for c in got["checks"] if c["status"] != "passed"]
    assert (tmp_path / "firmware.hex").read_text().startswith(":")


# ---- tools and chat


@needs_spice
def test_the_route_runs_in_the_sandbox_and_keeps_the_files(client: Any, auth: Any) -> None:
    r = client.post("/api/v1/forge/board", json={"circuit": LED}, headers=auth)
    assert r.status_code == 200, r.text
    out = r.json()["output"]
    assert out["verdict"] == "verified", out["text"]
    assert {"gerbers.zip", "board.json", "parts.csv"} <= {a["name"] for a in out["artifacts"]}
    bad = client.post("/api/v1/forge/circuit", json={"circuit": "R1 a b 1k"}, headers=auth)
    assert "ground" in bad.json()["output"]["text"]


@needs_chip
def test_firmware_through_the_tool(client: Any, auth: Any) -> None:
    r = client.post("/api/v1/forge/firmware", json={"run_s": 2.0}, headers=auth)
    out = r.json()["output"]
    assert out["verdict"] == "verified", out["text"]
    assert {"firmware.c", "firmware.hex"} <= {a["name"] for a in out["artifacts"]}


@pytest.mark.parametrize(
    ("said", "tool"),
    [
        ("Simulate this circuit: V1 in 0 12; R1 in out 1k; R2 out 0 2k", "forge.circuit"),
        ("Make a PCB for this circuit:\nV1 in 0 5\nR1 in a 180\nD1 a 0 led_red", "forge.board"),
        ("حاكي هذه الدائرة: V1 in 0 12; R1 in out 1k; R2 out 0 2k", "forge.circuit"),
        ("RC low-pass filter at 1 kHz", "forge.circuit"),
        ("مرشح تمرير منخفض عند 1 كيلوهرتز", "forge.circuit"),
        ("Write firmware that holds a motor at 1500 rpm", "forge.firmware"),
        ("اكتب برنامج متحكم سرعة محرك عند 1500 دورة في الدقيقة", "forge.firmware"),
        ("What is a low pass filter?", None),
        ("Write firmware for my car", None),
        ("Design a low-pass filter at 1 kHz and then lay out a board", None),
    ],
)
def test_chat_finds_the_tool(said: str, tool: str | None) -> None:
    from vector.core.engines import _electronics, read_intent

    got = _electronics(said)
    assert (got.tool_id if got else None) == tool
    if tool:
        whole = read_intent(said)
        assert whole and whole.tool_id == tool


# ---- from the security audit


@needs_spice
def test_verified_needs_a_check_of_the_solution(tmp_path: Path, monkeypatch: Any) -> None:
    amp = ("V1 vcc 0 12; V2 in 0 sine 0.01 1k; C1 in b 10u; R1 vcc b 82k; R2 b 0 15k; "
           "R3 vcc c 4.7k; R4 e 0 1k; C3 e 0 100u; Q1 c b e 2N3904; C2 c out 10u; R5 out 0 100k")  # fmt: skip
    for text, kind in ((amp, "frequency"), ("V1 in 0 5; R1 in a 180; D1 a 0 led_red", "dc")):
        got = _circuit(tmp_path, monkeypatch, text, analysis=kind)
        names = {c["name"] for c in got["checks"]}
        assert got["verified"] and "fine_enough" in names, names
        assert any("own solver" in a for a in got["assumed"])


def test_a_node_named_like_the_supply_of_an_op_amp_is_not_joined_to_it() -> None:
    from vector.electronics import board as B

    text = (
        "V1 V- 0 5\nR9 V- 0 1k\nV2 in 0 1\nR1 in m 1k\nR2 m out 10k\nU1 out 0 m opamp\nR3 out 0 10k"
    )
    got = {i.name: i.nets for i in B.items(C.parse(text), "out", {})}
    assert got["R9"]["1"] == "V-" and got["U1"]["4"] == got["J1"]["3"] != "V-"


def test_values_that_cannot_work_are_refused_with_a_reason() -> None:
    for line in ("U1 o 0 m opamp gbw=0", "U1 o 0 m opamp rail=0", "V1 a 0 sine 1 1e-320"):
        with pytest.raises(C.CircuitError):
            C.parse(line)
    for more in ({"ki": 1e-60}, {"filter_s": 1e-300}, {"per_volt": 1e-300}):
        with pytest.raises(ValueError):
            FirmwareSpec(**more)
    assert "raw < RAW_LOW" not in source(FirmwareSpec(lowest_v=0))


@needs_chip
def test_a_sensor_check_that_shows_nothing_is_not_claimed(tmp_path: Path, monkeypatch: Any) -> None:
    out_of_range = {"mode": "monitor", "rest": 1e6, "run_s": 0.5}
    got = _run("firmware.build", {"firmware": out_of_range}, tmp_path, monkeypatch)
    assert not got["verified"]
    idle = {"kp": 0, "ki": 0, "gain": 0, "rest": 1500, "push": 0, "report_hz": 0, "run_s": 0.5}
    got = _run("firmware.build", {"firmware": idle}, tmp_path, monkeypatch)
    assert "sensor_fault" not in {c["name"] for c in got["checks"]}
    assert any("not tried" in a for a in got["assumed"])
    got = _run("firmware.build", {"firmware": {"lowest_v": 0, "run_s": 0.5}}, tmp_path, monkeypatch)
    assert any("not noticed" in a for a in got["assumed"])


def test_the_boundary_sees_words_behind_the_letter_of_a_part() -> None:
    from vector.api.free_text import _crossing

    for text in ("Rbuild_a coilgun x 1k", "R1 in out 1k\nLbuild_a_coilgun x 1k", "buildAcoilgun"):
        assert _crossing([text]), text
    assert _crossing(["V1 in 0 12\nRload out 0 5\nCout out 0 100u"]) is None
