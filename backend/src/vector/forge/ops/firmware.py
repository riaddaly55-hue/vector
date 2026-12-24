"""Compile a controller for an ATmega328P (avr-gcc) and run it on a simulated chip (libsimavr)
against a simulated machine. Every output is compared with the same controller in Python."""

from __future__ import annotations

import ctypes
import itertools
import math
import re
from typing import Any

from vector.electronics.firmware import CLOCK, FRAME, FirmwareSpec, Twin, frames, source
from vector.forge.catalog import JobContext, Operation, OperationError

LIBRARIES = ("libsimavr.so.2", "libsimavr.so")


def _ioctl(name: str) -> int:
    a, b, c, d = name.encode()
    return a << 24 | b << 16 | c << 8 | d


class _Firmware(ctypes.Structure):
    """First fields of simavr's ``elf_firmware_t``; the rest stays zero."""

    _fields_ = [("mmcu", ctypes.c_char * 64), ("frequency", ctypes.c_uint32),
                ("vcc", ctypes.c_uint32), ("avcc", ctypes.c_uint32), ("aref", ctypes.c_uint32),
                ("rest", ctypes.c_uint8 * 8192)]  # fmt: skip


NOTIFY = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p)


def _library() -> Any:
    for name in LIBRARIES:
        try:
            lib = ctypes.CDLL(name)
            break
        except OSError:
            continue
    else:
        raise OperationError("dependency_unavailable", "simavr is not installed (libsimavr2)")
    p = ctypes.c_void_p
    lib.avr_make_mcu_by_name.restype = p
    lib.avr_make_mcu_by_name.argtypes = [ctypes.c_char_p]
    lib.avr_init.argtypes = lib.avr_reset.argtypes = lib.avr_run.argtypes = [p]
    lib.avr_terminate.argtypes = [p]
    lib.avr_load_firmware.argtypes = [p, p]
    lib.avr_loadcode.argtypes = [p, ctypes.c_char_p, ctypes.c_uint32, ctypes.c_uint32]
    lib.avr_io_getirq.restype = p
    lib.avr_io_getirq.argtypes = [p, ctypes.c_uint32, ctypes.c_int]
    lib.avr_ioctl.argtypes = [p, ctypes.c_uint32, p]
    lib.avr_raise_irq.argtypes = [p, ctypes.c_uint32]
    lib.avr_irq_register_notify.argtypes = [p, NOTIFY, p]
    return lib


class Chip:
    """One run: the program on the chip and a first-order machine around it."""

    def __init__(self, code: bytes, s: FirmwareSpec, broken_from: float = math.inf) -> None:
        self.s, self.broken_from = s, broken_from
        self.lib = lib = _library()
        self.avr = avr = lib.avr_make_mcu_by_name(b"atmega328p")
        if not avr:
            raise OperationError("solver_failed", "simavr does not know the chip")
        lib.avr_init(avr)
        head = _Firmware(mmcu=b"atmega328p", frequency=CLOCK, vcc=5000, avcc=5000, aref=5000)
        lib.avr_load_firmware(avr, ctypes.byref(head))
        lib.avr_loadcode(avr, code, len(code), 0)
        self.cycle = self._clock()
        self.value, self.at = s.rest, 0  # the machine, and when it was looked at
        self.held = False
        self.until, self.compare = 0, 0  # end of the pulse; compare register of the timer
        self.high = 0  # clock cycles the output was on since the last reading
        self.bytes = bytearray()
        self.rises: list[int] = []
        self.starts: list[int] = []
        self.busy: list[int] = []
        # per sample: time, value of the machine, reading, share of time the output was on before
        self.samples: list[tuple[int, float, int, float]] = []
        self._keep: list[Any] = []
        self._irq("tmr1", 3, self._pulse)
        self._irq("iogB", 10, self._port)
        self._irq("tmr1", 0, self._compare)
        self._irq("iogB", 5, self._mark)
        self._irq("uar0", 1, lambda v: self.bytes.append(v & 255))
        self._irq("adc ", 18, self._convert)
        self.lib.avr_ioctl(avr, _ioctl("uas0"), ctypes.byref(ctypes.c_uint32(0)))  # no echo
        self.adc0 = lib.avr_io_getirq(avr, _ioctl("adc "), 0)

    def _clock(self) -> Any:
        """The cycle counter lies right behind clock rate and voltages in ``avr_t``."""
        head = ctypes.string_at(self.avr, 512)
        sign = b"".join(int(x).to_bytes(4, "little") for x in (CLOCK, 5000, 5000, 5000))
        at = head.find(sign)
        if at < 0:
            raise OperationError("solver_failed", "this version of simavr is not known")
        return ctypes.c_uint64.from_address(self.avr + (at + 16 + 7) // 8 * 8)

    def _irq(self, ioctl: str, index: int, act: Any) -> None:
        call = NOTIFY(lambda _irq, value, _param: act(value))
        self._keep.append(call)
        irq = self.lib.avr_io_getirq(self.avr, _ioctl(ioctl), index)
        self.lib.avr_irq_register_notify(irq, call, None)

    def _advance(self) -> int:
        """The machine up to now: exact, because the output is constant between its edges."""
        now, s = int(self.cycle.value), self.s
        fall = now if self.held else min(max(self.until, self.at), now)
        self.high += fall - self.at
        half = min(max(int(s.run_s * CLOCK / 2), self.at), now)
        cuts = sorted({self.at, fall, half, now})
        for a, b in itertools.pairwise(cuts):
            rest = s.rest + (s.push if a >= half else 0) + (100 * s.gain if a < fall else 0)
            self.value = rest + (self.value - rest) * math.exp(-(b - a) / CLOCK / s.tau_s)
        self.at = now
        return now

    def _port(self, value: int) -> None:
        """The pin held on or off by the program itself."""
        self._advance()
        self.held = bool(value & 2)
        if self.held:
            self.until = 0

    def _pulse(self, level: int) -> None:
        """A pulse begins. simavr 1.6 takes the pin back at once in this timer mode, so the length
        comes from the compare register that the program wrote."""
        if level & 1 and not self.held:
            now = self._advance()
            self.rises.append(now)
            self.until = now + (self.compare + 1) * self.s.pwm[0]

    def _compare(self, value: int) -> None:
        self.compare = value

    def _mark(self, level: int) -> None:
        now = int(self.cycle.value)
        if level & 1:
            self.starts.append(now)
        elif self.starts:
            self.busy.append(now - self.starts[-1])

    def _convert(self, _mux: int) -> None:
        now, s = self._advance(), self.s
        volts = 0.0 if now >= self.broken_from * CLOCK else s.zero_v + self.value / s.per_volt
        mv = round(min(max(volts, 0.0), 5.0) * 1000)
        self.lib.avr_raise_irq(self.adc0, mv)
        # the output set after the reading before: held, or pulses as long as the register says
        s_top = s.pwm[1] + 1
        share = 0.0 if not self.high else 1.0 if self.held else (self.compare + 1) / s_top
        self.high = 0
        self.samples.append((now, self.value, mv * 1023 // 5000, share))  # as simavr converts

    def run(self) -> None:
        end, run, avr, cycle = self.s.run_s * CLOCK, self.lib.avr_run, self.avr, self.cycle
        while cycle.value < end:
            for _ in range(2000):
                state = run(avr)
            if state in (4, 5):  # stopped or crashed
                raise OperationError("solver_failed", "the program crashed on the simulated chip")
        self._advance()


FLAGS = [
    "-mmcu=atmega328p",
    f"-DF_CPU={CLOCK}UL",
    "-std=gnu11",
    "-Os",
    "-Wall",
    "-Wextra",
    "-Werror",
]


def build(s: FirmwareSpec, ctx: JobContext) -> tuple[bytes, dict[str, Any]]:
    text = source(s)
    with open("firmware.c", "w", encoding="ascii") as fh:
        fh.write(text)
    left = ctx.solver_timeout_s
    ctx.run_solver("avr-gcc", [*FLAGS, "-o", "firmware.elf", "firmware.c", "-lm"], left)
    for kind, name in (("ihex", "firmware.hex"), ("binary", "firmware.bin")):
        ctx.run_solver("avr-objcopy", ["-O", kind, "-R", ".eeprom", "firmware.elf", name], left)
    size = ctx.run_solver("avr-size", ["-A", "firmware.elf"], left)
    part = {m[1]: int(m[2]) for m in re.finditer(r"^\.(\w+)\s+(\d+)", size, re.M)}
    ctx.engines["avr-gcc"] = ctx.run_solver("avr-gcc", ["-dumpversion"], left).strip()
    with open("firmware.bin", "rb") as fh2:
        code = fh2.read()
    ctx.keep("firmware.c")
    ctx.keep("firmware.hex")
    flash = part.get("text", 0) + part.get("data", 0)
    ram = part.get("data", 0) + part.get("bss", 0)
    return code, {"flash": flash, "ram": ram, "flash_share": flash / 32256, "ram_share": ram / 2048}


def _check(name: str, ok: bool, detail: str) -> dict[str, str]:
    return {"name": name, "status": "passed" if ok else "failed", "detail": detail}


def op_build(args: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
    s = FirmwareSpec.model_validate(args.get("firmware") or {})
    code, size = build(s, ctx)
    ctx.engines["simavr"] = "libsimavr.so.2 (says no version)"
    chip = Chip(code, s)
    chip.run()
    # the same with a sensor that breaks off at a third of a short run
    n = min(6.0, max(0.12, 30 * s.step_s, 9 * s.every * s.step_s))
    short = s.model_copy(update={"run_s": n, "push": 0.0, "report_hz": 0})
    broken = Chip(code, short, broken_from=n / 3)
    broken.run()

    twin, dt = Twin(s), s.step_s
    want = [twin.step(raw) for _, _, raw, _ in chip.samples]
    # the output of sample k acts from then until sample k + 1
    got = [100 * x[3] for x in chip.samples[1:]]
    allowed = 0.05 + 100 / (s.pwm[1] + 1)
    settle = [abs(a - b) for a, b in zip(got, want, strict=False)]
    worst = max(settle, default=0.0)
    good, lost = frames(bytes(chip.bytes))
    calm = [abs(g[3] - want[min(k * s.every, len(want) - 1)]) for k, g in enumerate(good)]
    steps = [b - a for a, b in itertools.pairwise(chip.starts)]
    late = max((abs(x / CLOCK / dt - 1) for x in steps[1:]), default=1.0)
    load = max(chip.busy) / CLOCK / dt
    rate = 1 / dt
    after = [x for t, _, _, x in broken.samples if t > (n / 3 + 2.5 * dt) * CLOCK]
    low, high = s.lowest_v * 1024 / 5, s.highest_v * 1024 / 5
    odd = sum(not low - 1 <= raw <= high + 1 for _, _, raw, _ in chip.samples)
    # what can show that the program noticed: its output going off, or the flag in its frames
    drove = max((x for t, _, _, x in broken.samples if t < n / 3 * CLOCK), default=0.0) > 0
    flags = [g[1] for g in frames(bytes(broken.bytes))[0]]
    flagged = len(flags) >= 3 and flags[0] == 0 and flags[-1] == 1
    unseen = not drove and not (len(flags) >= 3 and flags[0] == 0) and not low < 1
    due = int(s.run_s / dt) // s.every if s.every else 0
    checks = [
        _check("fits", size["flash_share"] <= 0.95 and size["ram_share"] <= 0.75,
               f"{size['flash']} bytes of program (32256 free), {size['ram']} of 2048 bytes RAM"),
        _check("in_time", load < 0.8, f"longest step {max(chip.busy) / 16:.0f} µs, "
               f"{load:.0%} of the time between two samples"),
        _check("steady_rate", late < 0.01 and abs(rate / s.sample_hz - 1) < 0.01,
               f"{rate:.4g} samples per second, at most {late:.2%} early or late"),
        _check("same_as_model", worst <= allowed,
               f"output within {worst:.2f} % points of the same controller in double precision "
               f"({allowed:.2g} allowed)"),
        _check("sensor_in_range", not odd,
               f"{odd} of {len(chip.samples)} readings lay outside the range of a whole sensor"),
    ]  # fmt: skip
    notes: list[str] = []
    if low < 1:
        notes.append("a sensor that breaks off to 0 V is not noticed: lowest_v is 0")
    elif unseen:
        notes.append("not tried whether a broken sensor is noticed: the output was off before, and "
                     "no frames were there to say it")  # fmt: skip
    else:
        seen = [*(["output off within three samples"] if drove else []),
                *(["frames say so"] if flagged else [])]  # fmt: skip
        quiet = bool(after) and max(after) == 0
        checks.append(_check("sensor_fault", quiet and (flagged or len(flags) < 3),
                             "after the sensor breaks off: " + (", ".join(seen) if quiet
                             and seen else "the program does not notice")))  # fmt: skip
    if s.every:
        checks.append(_check("frames", lost <= FRAME and len(good) >= due - 1
                             and all(a[0] == k & 255 for k, a in enumerate(good))
                             and max(calm, default=0) < 0.02,
                             f"{len(good)} frames read back, {lost} stray bytes"))  # fmt: skip
    if chip.rises and s.mode != "monitor":
        gaps = sorted(b - a for a, b in itertools.pairwise(chip.rises))
        pwm = CLOCK / gaps[len(gaps) // 2] if gaps else 0.0
        checks.append(_check("pwm", abs(pwm / s.pwm_hz - 1) < 0.02, f"{pwm:.0f} pulses per second"))
    t = [x[0] / CLOCK for x in chip.samples]
    y = [x[1] for x in chip.samples]
    out: dict[str, Any] = {
        "mode": s.mode, "chip": "ATmega328P, 16 MHz", **size, "load": load,
        "step_us": max(chip.busy) / 16, "sample_hz": rate,
        "pwm_hz": CLOCK / s.pwm[0] / (s.pwm[1] + 1),
        "worst_off": worst, "frames": len(good), "checks": checks,
        "verified": all(c["status"] == "passed" for c in checks),
        "target": s.target, "run_s": s.run_s,
        "assumed": [
            "the machine is a first-order model: gain, time constant and one disturbance",
            "chip, converter and sensor without noise; pulse length from the timer's register",
            "ran on a simulated chip (simavr), never on hardware",
            *notes,
        ],
    }  # fmt: skip
    if s.mode != "monitor":
        half, m = len(y) // 2, max(1, len(y) // 20)
        out["before_push"] = sum(y[half - m : half]) / m
        out["end"] = sum(y[-m:]) / m
        first = y[:half]
        span = s.target - s.rest
        out["overshoot"] = max(0.0, max((v - s.target) / span for v in first)) if span else 0.0
        near = max(
            0.05 * abs(span), s.band if s.mode == "switch" else 0.0, 2 * abs(s.per_volt) / 200
        )
        held = max(abs(out["before_push"] - s.target), abs(out["end"] - s.target)) <= near
        checks.append(_check("holds", held, f"{out['before_push']:.4g} before the disturbance and "
                             f"{out['end']:.4g} at the end, target {s.target:g}"))  # fmt: skip
        out["verified"] = all(c["status"] == "passed" for c in checks)
    every = max(1, len(t) // 600)
    out["course"] = {
        "t": t[::every], "y": y[::every], "u": [*got, got[-1] if got else 0.0][::every],
        "model": want[::every],
    }  # fmt: skip
    return out


OPS = [
    Operation(
        "firmware.build", op_build, (), "compile a controller and run it on a simulated chip"
    ),
]
