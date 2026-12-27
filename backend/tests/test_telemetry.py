"""Telemetry (Directive #4: 9 and 13): frames, link, receiver, live feed, wearable display."""

from __future__ import annotations

import json
import math
import random
import struct
import time
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from vector.api.app import AppContext
from vector.core import engines as E
from vector.guardian.models import CAPABILITIES, Risk
from vector.telemetry.device import BENCH, Bench, Head
from vector.telemetry.frames import (
    Channel,
    Decoder,
    FirmwareDecoder,
    Frame,
    TelemetryError,
    crc16,
    encode,
    size,
)
from vector.telemetry.link import Link, LinkSpec, Receiver
from vector.telemetry.study import study, tags

WS = "ws://127.0.0.1:8765/api/v1/telemetry/ws"
DEVICE = "ws://127.0.0.1:8765/api/v1/telemetry/device"
TWO = [Channel("a", "V", -10, 10), Channel("b", "", 0, 1)]


def test_checksum_and_layout() -> None:
    assert crc16(b"123456789") == 0x29B1  # catalogue value of CRC-16/CCITT-FALSE
    data = encode(TWO, 7, 65535, 2**32 + 5, 3, [0.0, None])
    assert len(data) == size(2) == 17
    assert data[:3] == b"\xaa\x55\x0c" and struct.unpack_from("<BHIB", data, 3) == (7, 65535, 5, 3)
    assert struct.unpack_from("<HH", data, 11) == (32767, 0xFFFF)


def test_values_come_back_within_half_a_step() -> None:
    rng = random.Random(3)  # noqa: S311
    d = Decoder(TWO)
    for i in range(300):
        want = [rng.uniform(-10, 10), rng.random()]
        (f,) = d.feed(encode(TWO, 1, i, i, 0, list(want)))
        for c, w, g in zip(TWO, want, f.values, strict=True):
            assert g is not None and abs(g - w) <= c.step / 2 * 1.0001
    (f,) = d.feed(encode(TWO, 1, 0, 0, 0, [99.0, math.nan]))
    assert f.values == [10.0, None]  # outside: held at the end of the range; no number: no value


@pytest.mark.parametrize("cut", [1, 2, 7, 64])
def test_a_stream_is_read_however_it_is_cut_and_whatever_is_between(cut: int) -> None:
    rng = random.Random(cut)  # noqa: S311
    stream = b""
    for i in range(40):
        stream += encode(TWO, 1, i, i, 0, [1.0, 0.5]) + rng.randbytes(rng.randrange(6)) + b"\xaa"
    d, got = Decoder(TWO), []
    for i in range(0, len(stream), cut):
        got += d.feed(stream[i : i + cut])
    assert [f.count for f in got] == list(range(40)) and d.damaged <= 1


def test_every_single_flipped_bit_is_noticed() -> None:
    data = encode(TWO, 1, 5, 5, 0, [1.0, 0.5])
    for bit in range(len(data) * 8):
        bad = bytearray(data)
        bad[bit // 8] ^= 1 << bit % 8
        assert Decoder(TWO).feed(bytes(bad)) == []


def test_channels_are_plain() -> None:
    for name, unit, lo, hi in (("<b>", "", 0, 1), ("a", "<i>", 0, 1), ("a", "", 1, 1), ("", "", 0, 1),
                               ("a", "", 0, math.inf), ("a\n", "", 0, 1)):  # fmt: skip
        with pytest.raises(TelemetryError):
            Channel(name, unit, lo, hi)


def test_frames_of_the_firmware_lab_are_read() -> None:
    def one(n: int, y: float) -> bytes:
        body = struct.pack("<BBfH", n & 255, 0, y, 5000)
        return b"\xaa\x55" + body + struct.pack("<H", crc16(body))

    d = FirmwareDecoder()
    got = d.feed(b"x" + b"".join(one(n, n * 1.5) for n in range(250, 262)), 2.0)
    assert [f.count for f in got] == list(range(250, 262)) and got[3].values == [379.5, 50.0]


def _f(n: int, t: float) -> Frame:
    return Frame(1, n & 0xFFFF, round(t * 1e6) & 0xFFFFFFFF, 0, [0.0])


def test_receiver_counts_gaps_late_and_double_frames_over_the_wraps() -> None:
    r = Receiver(timeout_s=0.25)
    t0 = 2**32 / 1e6 - 0.015  # the clock of the device wraps in between, and so does the count
    got = [r.take(_f(65534 + n, t0 + n * 0.01), 10 + n * 0.01 + 0.005) for n in (0, 1, 2, 5, 4, 4)]
    assert [g[0] for g in got] == [True, True, True, True, False, False]
    assert (r.seen, r.missing, r.late, r.again) == (5, 1, 1, 1)
    assert got[3][1] - got[0][1] == pytest.approx(0.05, abs=2e-6)
    assert got[4][1] - got[0][1] == pytest.approx(0.04, abs=2e-6)
    r.take(_f(65534 + 6, t0 + 1.0), 11.0)
    assert r.outages == 1 and r.longest_s == pytest.approx(0.955) and not r.stale(11.2)
    assert r.stale(11.3)


def test_a_first_frame_that_was_overtaken_keeps_its_time() -> None:
    r = Receiver()
    assert r.take(_f(2, 0.02), 1.0) == (True, 0.02) and r.take(_f(0, 0.0), 1.01) == (False, 0.0)
    assert (r.seen, r.missing, r.late, r.again) == (2, 1, 1, 0)


def test_loss_on_a_noisy_cable_is_as_theory_says() -> None:
    lost, want, n = 0.0, 0.0, 0
    for seed in range(4):
        d = study(LinkSpec(bit_error=2e-4), 8, 100, 60, 50, 500, seed=seed)
        lost += d["lost"] / 4
        want, n = d["lost_theory"], n + d["frames"]
        assert d["ok"], d["checks"]
    assert want == pytest.approx(1 - (1 - 2e-4) ** 290)
    assert abs(lost - want) < 3 * math.sqrt(want * (1 - want) / n)


def test_lost_and_late_packets_are_as_theory_says() -> None:
    s = LinkSpec(kind="radio", loss=0.05, burst=5, delay_ms=8, jitter_ms=6)
    ds = [study(s, 6, 200, 60, 30, 5000, seed=k) for k in range(1, 6)]
    assert sum(d["lost"] for d in ds) / 5 == pytest.approx(0.05, abs=0.008)
    assert ds[0]["late_theory"] == pytest.approx(math.exp(-22 / 6))
    assert sum(d["late"] for d in ds) / 5 == pytest.approx(ds[0]["late_theory"], rel=0.12)
    assert all(d["clock_ppm"] == pytest.approx(50, abs=5) for d in ds)
    assert all(d["ok"] and d["wrong"] == 0 for d in ds), [d["checks"] for d in ds]


def test_a_line_too_slow_is_said_so() -> None:
    d = study(LinkSpec(baud=9600), 8, 100, 20, 50, 500)
    assert d["load"] == pytest.approx(29 * 10 * 100 / 9600) and not d["ok"]
    assert d["got"] == pytest.approx(20 * 9600 / 290, rel=0.02) and d["dropped_by_device"] > 1000
    assert study(LinkSpec(baud=9600), 8, d["rate_most_hz"], 20, 50, 500)["ok"]


def test_changing_the_link_while_it_runs_takes_effect() -> None:
    k = Link(LinkSpec())
    assert all(k.send(i, b"12345") for i in range(100))
    k.change(LinkSpec(kind="radio", loss=0.9))
    assert sum(k.send(100 + i, b"1") is None for i in range(1000)) == pytest.approx(900, abs=60)


def test_motor_on_the_stand_settles_where_the_equations_say() -> None:
    m = Bench()
    for _ in range(400):
        m.step(0.01)
    w = 3000 * math.pi / 30
    assert m.w == pytest.approx(w, rel=1e-3)
    amps = (0.8 + 2e-4 * w) / m.KT
    assert m.amps == pytest.approx(amps, rel=0.01)
    assert m.volts == pytest.approx(m.KT * w + amps * m.R * (1 + 0.0039 * (m.temp - 25)), rel=0.01)
    m.fault = "sensor"
    vals, state = m.read()
    assert vals[4] is None and state & 1
    hot = Bench()
    hot.load, hot.fault = 2.5, "cooling"
    for _ in range(1500):
        hot.step(0.02)
    assert hot.read()[1] & 2


def test_a_tag_on_a_display_is_off_by_the_delay_and_prediction_helps() -> None:
    s = LinkSpec(kind="radio", delay_ms=40)
    d = tags(s, 200, 60, 10, True, 60)
    assert d["checks"][1]["status"] == "passed" and d["ahead_p95_deg"] < d["plain_p95_deg"] / 5
    assert d["delay_ms"] == pytest.approx(50 + 2.5, abs=1.5)  # link, display, half a frame
    slow = tags(s, 200, 60, 60, False, 60)
    assert slow["plain_rms_deg"] / d["plain_rms_deg"] == pytest.approx(102.5 / 52.5, rel=0.04)
    y, dy = Head.at(Head.YAW, 3.0)
    assert dy == pytest.approx((Head.at(Head.YAW, 3.0001)[0] - y) / 1e-4, rel=1e-2)


def test_chat_sentences() -> None:
    a = E.read_intent("Telemetry of 8 channels at 100 Hz over 115200 baud")
    assert a and (a.tool_id, a.arguments) == (
        "telemetry.link", {"channels": 8, "rate_hz": 100.0, "baud": 115200})  # fmt: skip
    b = E.read_intent("Check a radio telemetry link: 6 channels at 50 Hz with 3 % loss")
    assert b and b.arguments == {"channels": 6, "rate_hz": 50.0, "kind": "radio", "loss": 0.03}
    c = E.read_intent("افحص وصلة قياس عن بعد: 6 قنوات بسرعة 50 هرتز 57600 باود")
    assert c and c.arguments["baud"] == 57600
    for text in ("telemetry of 8 channels", "why is telemetry of 8 channels at 100 Hz over 9600 baud bad",
                 "Telemetry of 99 channels at 100 Hz over 9600 baud"):  # fmt: skip
        got = E.read_intent(text)
        assert got is None or got.tool_id != "telemetry.link", text


# ---- live


def _open(client: TestClient, ctx: AppContext) -> Any:
    return client.websocket_connect(WS, subprotocols=["vector.telemetry.v1", f"token.{ctx.token}"])


def _until(ws: Any, kind: str, ok: Any = lambda e: True, tries: int = 200) -> dict[str, Any]:
    for _ in range(tries):
        e: dict[str, Any] = json.loads(ws.receive_text())
        if e["type"] == kind and ok(e):
            return e
    raise AssertionError(f"no {kind}")


def test_capabilities() -> None:
    assert CAPABILITIES["telemetry.model"].min_risk is Risk.R0
    assert CAPABILITIES["telemetry.feed"].min_risk is Risk.R1


@pytest.mark.parametrize(
    "protocols", [[], ["vector.telemetry.v1"], ["vector.telemetry.v1", "token.x"]]
)
def test_viewer_needs_the_token(client: TestClient, protocols: list[str]) -> None:
    with pytest.raises(WebSocketDisconnect), client.websocket_connect(WS, subprotocols=protocols):
        pass


def test_live_view_of_a_simulated_device(client: TestClient, ctx: AppContext) -> None:
    with _open(client, ctx) as ws:
        assert _until(ws, "ready")["viewers"] == 3
        ws.send_text(json.dumps({"cmd": "start", "device": "head", "rate_hz": 100}))
        chans = _until(ws, "channels")["channels"]
        assert [c["name"] for c in chans][:2] == ["yaw", "pitch"]
        rows: list[Any] = []
        while len(rows) < 40:
            e = _until(ws, "data")
            rows += e["rows"]
            assert len(e["real"]) == 2
        for r in rows:
            assert r[5] == pytest.approx(Head.at(Head.YAW, r[0])[0], abs=0.02)
        ws.send_text(json.dumps({"cmd": "link", "link": {"kind": "radio", "loss": 0.5}}))
        _until(ws, "data", lambda e: e["stats"]["missing"] > 5)
        ws.send_text(json.dumps({"cmd": "machine", "fault": "sensor"}))
        _until(ws, "data", lambda e: any(r[10] is None and r[3] & 1 for r in e["rows"]))
        for bad in ("{", '{"cmd":"run"}', '{"cmd":"start","rate_hz":1e9}', '{"cmd":"stop","x":1}'):
            ws.send_text(bad)
            _until(ws, "error")
        ws.send_text(json.dumps({"cmd": "stop"}))
        _until(ws, "stopped")
    assert "telemetry.close" in {e.action for e in ctx.guardian.audit.recent()}


def _pair(ws: Any) -> list[str]:
    ws.send_text(json.dumps({"cmd": "pair"}))
    e = _until(ws, "pair")
    assert e["path"] == "/api/v1/telemetry/device" and len(e["code"]) >= 20
    return ["vector.telemetry.device.v1", f"code.{e['code']}"]


def test_a_device_with_a_code_is_shown_and_the_code_works_once(
    client: TestClient, ctx: AppContext
) -> None:
    with _open(client, ctx) as ws:
        kinds = _pair(ws)
        with client.websocket_connect(DEVICE, subprotocols=kinds) as dev:
            dev.send_text(json.dumps({"channels": [
                {"name": "a", "unit": "V", "low": -10, "high": 10}, {"name": "b", "low": 0, "high": 1}
            ]}))  # fmt: skip
            assert _until(ws, "channels")["source"] == "device"
            data = b"".join(encode(TWO, 1, i, i * 1000, 0, [2.5, 0.5]) for i in (0, 1, 3))
            dev.send_bytes(data[:20])
            dev.send_bytes(data[20:])
            e = _until(ws, "data", lambda e: e["stats"]["got"] == 3)
            assert e["stats"]["missing"] == 1
            with pytest.raises(WebSocketDisconnect), client.websocket_connect(DEVICE, subprotocols=kinds):  # fmt: skip
                pass
        _until(ws, "gone")


@pytest.mark.parametrize("first", ["{}", '{"channels":[]}', "nonsense", json.dumps(
    {"channels": [{"name": "<script>", "low": 0, "high": 1}]})])  # fmt: skip
def test_a_device_must_say_what_it_sends(client: TestClient, ctx: AppContext, first: str) -> None:
    with _open(client, ctx) as ws, client.websocket_connect(DEVICE, subprotocols=_pair(ws)) as dev:
        dev.send_text(first)
        _until(ws, "gone")


def test_a_device_that_sends_too_much_is_cut_off(client: TestClient, ctx: AppContext) -> None:
    with _open(client, ctx) as ws, client.websocket_connect(DEVICE, subprotocols=_pair(ws)) as dev:
        dev.send_text('{"format":"firmware"}')
        _until(ws, "channels")
        for _ in range(8):
            dev.send_bytes(bytes(60_000))
        assert "200 kB" in _until(ws, "gone")["message"]


def test_no_device_without_a_code_and_none_after_the_time(
    client: TestClient, ctx: AppContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector.api import telemetry as T

    for code in ("", "x" * 24, ctx.token):
        with pytest.raises(WebSocketDisconnect), client.websocket_connect(
            DEVICE, subprotocols=["vector.telemetry.device.v1", f"code.{code}"]):  # fmt: skip
            pass
    monkeypatch.setattr(T, "CODE_S", 0.01)
    with _open(client, ctx) as ws:
        kinds = _pair(ws)
        time.sleep(0.05)
        with pytest.raises(WebSocketDisconnect), client.websocket_connect(DEVICE, subprotocols=kinds):  # fmt: skip
            pass


def test_at_most_three_viewers(client: TestClient, ctx: AppContext) -> None:
    with _open(client, ctx) as a, _open(client, ctx) as b, _open(client, ctx) as c:
        for ws in (a, b, c):
            _until(ws, "ready")
        with _open(client, ctx) as d:
            assert "3 live feeds" in _until(d, "error")["message"]


def test_bench_channels_fit_their_ranges() -> None:
    m = Bench()
    m.target, m.load = 4000, 3
    for _ in range(300):
        m.step(0.01)
        for c, v in zip(BENCH, m.read()[0], strict=True):
            assert v is not None and c.low <= v <= c.high, c.name


def test_firmware_frames_in_one_piece_are_spread_over_time() -> None:
    def one(n: int) -> bytes:
        body = struct.pack("<BBfH", n, 0, 1.0, 100)
        return b"\xaa\x55" + body + struct.pack("<H", crc16(body))

    d = FirmwareDecoder()
    first = d.feed(one(1), 1.0)
    rest = d.feed(one(2) + one(3) + one(4) + one(5), 1.2)
    assert [f.t_us for f in first + rest] == [1_000_000, 1_050_000, 1_100_000, 1_150_000, 1_200_000]


# ---- from the security audit --------------------------------------------------------------------
@pytest.mark.parametrize("step", [1, 2001, 32767, -1, 7919])
def test_odd_counts_do_not_slow_the_server(step: int) -> None:
    data = [encode(TWO, 1, i * step % 65536, i * 100, 0, [1.0, 0.5]) for i in range(4000)]
    d, r = Decoder(TWO), Receiver()
    began = time.process_time()
    for x in data:
        for f in d.feed(x):
            r.take(f, 0.0)
    assert time.process_time() - began < 1.0  # it was 30 s of work for one second of data
    assert r.missing >= 0


def test_a_device_that_starts_again_is_followed() -> None:
    r = Receiver()
    for i in range(40000, 40010):
        r.take(_f(i, i / 100), i / 100)
    now = 400.1
    assert not r.take(_f(0, 0.0), now)[0]  # once can be a stray frame
    got = [r.take(_f(i, i / 100), now + i / 100) for i in (1, 2, 3)]
    assert [fresh for fresh, _ in got] == [True] * 3 and r.missing == 0 and r.outages == 1
    assert got[0][1] == pytest.approx(now + 0.01, abs=0.02)  # its time goes on from here
    r.take(_f(2, 0.02), now)
    assert r.again == 2


def test_a_quick_start_again_inside_the_window_is_followed_too() -> None:
    r = Receiver()
    for i in range(5000):
        r.take(_f(i, i / 100), i / 100)
    got = [r.take(_f(i, i / 100), 50 + i / 100)[0] for i in range(20)]
    assert got == [False] * 9 + [True] * 11 and r.missing == 0


def test_frames_that_come_far_too_late_are_refused_in_words() -> None:
    with pytest.raises(ValueError, match="send less often"):
        study(LinkSpec(kind="radio", jitter_ms=2000, delay_ms=5000), 8, 2000, 30, 50, 200)


def test_a_viewer_that_does_not_read_is_closed(
    client: TestClient, ctx: AppContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector.api import telemetry as T

    monkeypatch.setattr(T, "SEND_S", 0.1)
    real, stuck = T.WebSocket.send_text, {"on": False}

    async def slow(self: Any, data: str) -> None:
        if stuck["on"]:
            await T.asyncio.sleep(60)
        await real(self, data)

    monkeypatch.setattr(T.WebSocket, "send_text", slow)
    began = time.monotonic()
    with _open(client, ctx) as ws:
        ws.send_text(json.dumps({"cmd": "start"}))
        _until(ws, "channels")
        stuck["on"] = True
        with pytest.raises(WebSocketDisconnect):
            while True:
                ws.receive_text()
    assert time.monotonic() - began < 15
    assert "telemetry.close" in {e.action for e in ctx.guardian.audit.recent()}


def test_refused_devices_are_counted_in_one_entry(client: TestClient, ctx: AppContext) -> None:
    for _ in range(30):
        with pytest.raises(WebSocketDisconnect), client.websocket_connect(
            DEVICE, subprotocols=["vector.telemetry.device.v1", f"code.{'x' * 32}"]):  # fmt: skip
            pass
    assert sum(e.action == "telemetry.device" for e in ctx.guardian.audit.recent()) == 1


@pytest.mark.parametrize("second", [
    '{"cmd":"x"}', None])  # fmt: skip
def test_what_a_device_did_wrong_is_said(client: TestClient, ctx: AppContext, second: Any) -> None:
    one = {"name": "a", "unit": "V", "low": -10, "high": 10}
    with _open(client, ctx) as ws, client.websocket_connect(DEVICE, subprotocols=_pair(ws)) as dev:
        dev.send_text(json.dumps({"channels": [one] if second else [one, {**one, "name": "A"}]}))
        if second:
            dev.send_text(second)
        said = _until(ws, "gone")["message"]
        assert ("as bytes" if second else "same name") in said
