"""Before building: does a link carry the data, and does a tag stay on the thing it names?"""

from __future__ import annotations

import heapq
import math
from typing import Any

from vector.telemetry.device import HEAD, Head
from vector.telemetry.frames import Channel, Decoder, encode, size
from vector.telemetry.link import WINDOW, Link, LinkSpec, Receiver

FRAMES = 60_000


def _share(sorted_: list[float], q: float) -> float:
    if not sorted_:
        return 0.0
    x = q * (len(sorted_) - 1)
    i = int(x)
    j = min(i + 1, len(sorted_) - 1)
    return sorted_[i] + (sorted_[j] - sorted_[i]) * (x - i)


def _check(name: str, ok: bool, detail: str) -> dict[str, Any]:
    return {"name": name, "status": "passed" if ok else "failed", "detail": detail}


def _loss(s: LinkSpec, n: int) -> float:
    """Share of frames that a link takes away, by theory."""
    if s.kind == "radio":
        return s.loss
    return -math.expm1(10 * n * math.log1p(-s.bit_error))


def study(s: LinkSpec, channels: int, rate_hz: float, seconds: float, buffer_ms: float,
          timeout_ms: float, ppm: float = 50.0, seed: int = 1) -> dict[str, Any]:  # fmt: skip
    n = int(rate_hz * seconds)
    if not 20 <= n <= FRAMES:
        raise ValueError(f"rate times length must give 20 to {FRAMES} frames, not {n}")
    if s.kind == "radio" and s.jitter_ms / 1000 * rate_hz * 12 > WINDOW:
        raise ValueError(
            f"at {rate_hz:g} frames a second a delay of {s.jitter_ms:g} ms brings frames so late "
            "that their count could be mistaken; send less often"
        )
    chans = [Channel(f"c{i}", "", -1, 1) for i in range(channels)]
    long, link = size(channels), Link(s, seed)
    decoder, rx = Decoder(chans), Receiver(timeout_ms / 1000)
    ways: list[tuple[float, int, bytes]] = []
    for i in range(n):
        t = i / rate_hz
        clock = round(t * (1 + ppm * 1e-6) * 1e6)
        vals: list[float | None] = [math.sin(0.7 * t + k) for k in range(channels)]
        got = link.send(t, encode(chans, 1, i, clock, 0, vals))
        if got:
            heapq.heappush(ways, (got[0], i, got[1]))
    ages: list[float] = []
    worst, used, wrong, points = 0.0, 0, 0, []
    while ways:
        now, _, data = heapq.heappop(ways)
        for f in decoder.feed(data):
            _, t_dev = rx.take(f, now)
            sent = t_dev / (1 + ppm * 1e-6)
            age = now - sent
            ages.append(age)
            points.append((sent, age))
            used += age <= buffer_ms / 1000
            off = max(abs((v if v is not None else 9) - math.sin(0.7 * sent + k))
                      for k, v in enumerate(f.values))  # fmt: skip
            wrong += off > 0.01
            worst = max(worst, off if off <= 0.01 else 0.0)
    ages.sort()
    got_n = decoder.good
    lost, thought = 1 - got_n / n, _loss(s, long)
    need = long * 10 * rate_hz if s.kind == "serial" else long * 8 * rate_hz
    load = need / s.baud if s.kind == "serial" else None
    # bursts of lost packets are fewer independent events than packets
    many = 2 * max(s.burst, 1 / (1 - s.loss)) - 1 if s.kind == "radio" else 1.0
    band = 4 * math.sqrt(max(thought * (1 - thought), 0) * many / n) + 1 / n
    checks = []
    if load is not None:
        checks.append(_check("line_wide_enough", load <= 0.8,
                             f"the line is busy {load:.0%} of the time, 80 % allowed"))  # fmt: skip
    if load is None or load <= 1:
        checks.append(_check("loss_as_theory", abs(lost - thought) <= band,
                             f"{lost:.3%} of the frames lost, theory {thought:.3%} "
                             f"(chance allows {band:.3%})"))  # fmt: skip
    checks.append(_check("nothing_wrong_passed", wrong == 0,
                         f"{wrong} damaged frames got through the checksum"))  # fmt: skip
    late = 1 - used / got_n if got_n else 1.0
    late_theory = None
    if s.kind == "radio":
        room = buffer_ms - s.delay_ms
        late_theory = (
            0.0
            if room >= 0 and not s.jitter_ms
            else 1.0
            if room < 0
            else math.exp(-room / s.jitter_ms)
        )
        spread = 4 * math.sqrt(max(late_theory * (1 - late_theory), 0) / max(got_n, 1)) + 1 / max(
            got_n, 1
        )
        checks.append(_check("late_as_theory", abs(late - late_theory) <= spread,
                             f"{late:.3%} came after the buffer of {buffer_ms:g} ms, "
                             f"theory {late_theory:.3%}"))  # fmt: skip
    useful = used / n
    outages = rx.outages + (rx.arrived is None or n / rate_hz - rx.arrived > timeout_ms / 1000)
    checks.append(_check("no_outage", outages == 0,
                         f"{outages} times no data for more than {timeout_ms:g} ms, "
                         f"longest {rx.longest_s * 1000:.0f} ms"))  # fmt: skip
    # the clock of the device against ours: least delay of the first and the last third
    skew = None
    if got_n >= 30 and seconds >= 5 and (load is None or load <= 1):
        points.sort()
        third = len(points) // 3
        raw = [(p, p + a - p * (1 + ppm * 1e-6)) for p, a in points]
        a, b = (min(part, key=lambda q: q[1]) for part in (raw[:third], raw[-third:]))
        skew = (a[1] - b[1]) / (b[0] - a[0]) * 1e6
    hist, top = [0] * 30, max(ages[-1] if ages else 0.0, 1e-6) * 1.0001
    for x in ages:
        hist[int(x / top * 30)] += 1
    return {
        "frames": n, "got": got_n, "frame_bytes": long, "bits_per_s": need, "load": load,
        "lost": lost, "lost_theory": thought, "damaged": decoder.damaged, "wrong": wrong,
        "dropped_by_device": link.dropped, "late": late, "late_theory": late_theory,
        "useful": useful, "outages": outages, "longest_gap_ms": rx.longest_s * 1000,
        "out_of_order": rx.late,
        "delay_ms": {"p50": _share(ages, 0.5) * 1000, "p95": _share(ages, 0.95) * 1000,
                     "p99": _share(ages, 0.99) * 1000, "most": (ages[-1] if ages else 0) * 1000},
        "rate_most_hz": 0.8 * s.baud / (long * 10) if s.kind == "serial" else None,
        "clock_ppm": skew, "clock_ppm_true": ppm, "value_error": worst,
        "delays": {"ms": [(i + 0.5) / 30 * top * 1000 for i in range(30)], "count": hist},
        "checks": checks,
        "ok": all(c["status"] == "passed" for c in checks),
    }  # fmt: skip


def tags(s: LinkSpec, rate_hz: float, show_hz: float, show_ms: float, ahead: bool,
         seconds: float = 30.0, fov_deg: float = 30.0, pixels: int = 1280,
         allowed_deg: float = 0.5, seed: int = 1) -> dict[str, Any]:  # fmt: skip
    """A tag drawn at the reported angle of a moving head: how far it is from the thing itself."""
    n = int(rate_hz * seconds)
    if not 20 <= n <= FRAMES:
        raise ValueError(f"rate times length must give 20 to {FRAMES} frames, not {n}")
    link, dec = Link(s, seed), Decoder(HEAD)
    come: list[tuple[float, int, bytes]] = []
    for i in range(n):
        t = i / rate_hz
        (y, dy), (p, dp) = Head.at(Head.YAW, t), Head.at(Head.PITCH, t)
        got = link.send(t, encode(HEAD, 2, i, round(t * 1e6), 0, [y, p, dy, dp, 0.0, 25.0]))
        if got:
            come.append((got[0], i, got[1]))
    come.sort()
    rx, k = Receiver(), 0
    now_t: float | None = None
    held: list[float | None] = []
    plain, led, delays = [], [], []
    course: dict[str, list[float]] = {"t": [], "real": [], "plain": [], "ahead": []}
    for j in range(int(show_hz * seconds)):
        draw = j / show_hz
        while k < len(come) and come[k][0] <= draw:
            for f in dec.feed(come[k][2]):
                fresh, td = rx.take(f, come[k][0])
                if fresh:
                    now_t, held = td, f.values
            k += 1
        if now_t is None or draw < 1:
            continue
        seen = draw + show_ms / 1000  # when its light reaches the eye
        (y, _), (p, _) = Head.at(Head.YAW, seen), Head.at(Head.PITCH, seen)
        y0, p0, dy, dp = (v if v is not None else 0.0 for v in held[:4])
        d = seen - now_t
        delays.append(d)
        plain.append(math.hypot(y - y0, p - p0))
        led.append(math.hypot(y - y0 - dy * d, p - p0 - dp * d))
        if draw < 11:
            for key, v in zip(course, (draw, y, y0, y0 + dy * d), strict=True):
                course[key].append(v)
    if not plain:
        raise ValueError("no data arrived at the display")
    # reference: a sine against itself, late by d, differs by 2·a·sin(π·f·d) at its peak
    mean = sum(delays) / len(delays)
    power = sum(2 * (a * math.sin(math.pi * f * d)) ** 2
                for a, f, _ in Head.YAW + Head.PITCH for d in delays) / len(delays)  # fmt: skip
    rms = math.sqrt(sum(x * x for x in plain) / len(plain))
    plain.sort()
    led.sort()
    chosen, px = led if ahead else plain, pixels / fov_deg
    p95 = _share(chosen, 0.95)
    return {
        "delay_ms": mean * 1000, "plain_rms_deg": rms, "theory_rms_deg": math.sqrt(power),
        "plain_p95_deg": _share(plain, 0.95), "ahead_p95_deg": _share(led, 0.95),
        "p95_deg": p95, "p95_px": p95 * px, "allowed_deg": allowed_deg,
        "course": course,
        "checks": [
            _check("tag_stays", p95 <= allowed_deg,
                   f"95 % of the time within {p95:.2f}°, {allowed_deg:g}° allowed"),
            _check("as_theory", abs(rms / math.sqrt(power) - 1) <= 0.05,
                   f"error {rms:.3f}° rms, theory of a delayed sine {math.sqrt(power):.3f}°"),
        ],
    }  # fmt: skip
