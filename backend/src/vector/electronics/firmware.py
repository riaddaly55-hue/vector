"""Firmware for an ATmega328P (16 MHz): a sampled controller, a switch with a band, or readings.

The program is made from checked numbers, never from text of a request. The same controller in
Python (``Twin``) is the reference for the compiled program.
"""

from __future__ import annotations

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

CLOCK = 16_000_000
BAUDS = {9600: 207, 19200: 103, 38400: 51, 57600: 34, 115200: 16}  # double speed
SCALES = {1: 1, 8: 2, 64: 3, 256: 4, 1024: 5}


class FirmwareSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    mode: Literal["pid", "switch", "monitor"] = "pid"
    target: float = Field(1500.0, ge=-1e6, le=1e6, description="value to hold, in sensor units")
    kp: float = Field(0.03, ge=-1e6, le=1e6, description="% output per unit of error")
    ki: float = Field(0.4, ge=-1e6, le=1e6, description="% per unit and second")
    kd: float = Field(0.0, ge=-1e6, le=1e6)
    filter_s: float = Field(0.02, ge=1e-4, le=100, description="filter of the derivative")
    band: float = Field(1.0, ge=0, le=1e6, description="switch: on below target - band/2")
    zero_v: float = Field(0.5, ge=0, le=5, description="sensor voltage at value 0")
    per_volt: float = Field(1000.0, ge=-1e6, le=1e6, description="sensor units per volt")
    lowest_v: float = Field(0.2, ge=0, le=5, description="below: sensor broken, output off")
    highest_v: float = Field(4.8, ge=0, le=5, description="above: sensor broken, output off")
    sample_hz: float = Field(200.0, ge=1, le=2000)
    pwm_hz: float = Field(2000.0, ge=20, le=40_000)
    report_hz: float = Field(20.0, ge=0, le=100, description="frames per second on the serial line")
    baud: Literal[9600, 19200, 38400, 57600, 115200] = 57600
    # the machine the program is tried against: a first-order plant
    gain: float = Field(30.0, ge=-1e6, le=1e6, description="units per % output at rest")
    tau_s: float = Field(0.15, ge=1e-3, le=1000)
    rest: float = Field(0.0, ge=-1e6, le=1e6, description="value without output")
    push: float = Field(-300.0, ge=-1e6, le=1e6, description="disturbance from half time on, units")
    run_s: float = Field(3.0, ge=0.05, le=6)

    @model_validator(mode="after")
    def _fits(self) -> Self:
        if self.per_volt == 0:
            raise ValueError("per_volt must not be zero")
        for key in ("target", "kp", "ki", "kd", "band", "zero_v", "per_volt"):
            if 0 < abs(getattr(self, key)) < 1e-9:  # float32 on the chip has no such steps
                raise ValueError(f"{key} is too close to zero: use 0 or at least 1e-9")
        if self.lowest_v >= self.highest_v:
            raise ValueError("lowest_v must lie below highest_v")
        volts = self.zero_v + self.target / self.per_volt
        if self.mode != "monitor" and not self.lowest_v < volts < self.highest_v:
            raise ValueError(
                f"the sensor gives {volts:.3g} V at the target, outside {self.lowest_v:g} to "
                f"{self.highest_v:g} V"
            )
        if self.report_hz and self.baud / 10 < 1.5 * FRAME * self.report_hz:
            raise ValueError("the serial line is too slow for so many frames: raise the baud rate")
        if self.report_hz > self.sample_hz:
            raise ValueError("report_hz cannot be above sample_hz")
        if self.run_s * self.sample_hz < 10:
            raise ValueError("the trial must last at least ten samples")
        return self

    @property
    def pwm(self) -> tuple[int, int]:
        """Prescaler and top of the 16-bit PWM timer."""
        for scale in SCALES:
            top = round(CLOCK / scale / self.pwm_hz) - 1
            if top <= 65535:
                return scale, top
        raise ValueError("pwm_hz is too low")

    @property
    def step_s(self) -> float:
        scale, top, times = self.sampling
        return scale * (top + 1) * times / CLOCK

    @property
    def sampling(self) -> tuple[int, int, int]:
        scale, top = _split(self.sample_hz)
        return scale, top % 256, top // 256 + 1

    @property
    def every(self) -> int:
        """Samples between two frames."""
        return max(1, round(1 / self.step_s / self.report_hz)) if self.report_hz else 0


def _split(hz: float) -> tuple[int, int]:
    """8-bit timer: prescaler, and top + 256·(repeats - 1), nearest to the rate."""
    best: tuple[float, int, int] | None = None
    for scale in (64, 256, 1024):
        for times in range(1, 200):
            top = round(CLOCK / scale / times / hz) - 1
            if not 20 <= top <= 255:
                continue
            off = abs(scale * times * (top + 1) / CLOCK * hz - 1)
            if best is None or off < best[0] - 1e-12:
                best = off, scale, top + 256 * (times - 1)
    if best is None:
        raise ValueError("no timer setting for this sample_hz")
    return best[1], best[2]


# sync 2, count 1, state 1, reading 4, output 2, check 2
FRAME = 12


def crc16(data: bytes) -> int:
    """CRC-16/CCITT-FALSE."""
    crc = 0xFFFF
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021 if crc & 0x8000 else crc << 1) & 0xFFFF
    return crc


class Twin:
    """The controller step by step as the program does it, in double precision."""

    def __init__(self, s: FirmwareSpec) -> None:
        ts = s.step_s
        self.s, self.ki_t = s, s.ki * ts
        self.a, self.b = s.filter_s / (s.filter_s + ts), s.kd / (s.filter_s + ts)
        self.i = self.d = self.last = 0.0
        self.first, self.on = True, False

    def step(self, raw: int) -> float:
        """Output in % for one reading of the converter (0 to 1023)."""
        s = self.s
        volts = raw * 5 / 1024
        if not s.lowest_v <= volts <= s.highest_v:
            self.i = self.d = 0.0
            self.first, self.on = True, False
            return 0.0
        y = (volts - s.zero_v) * s.per_volt
        if s.mode == "monitor":
            return 0.0
        if s.mode == "switch":
            if y < s.target - s.band / 2:
                self.on = True
            elif y > s.target + s.band / 2:
                self.on = False
            return 100.0 if self.on else 0.0
        e = s.target - y
        if self.first:
            self.last, self.first = y, False
        self.d = self.a * self.d - self.b * (y - self.last)
        self.last = y
        new = self.i + self.ki_t * e
        u = s.kp * e + new + self.d
        out = min(max(u, 0.0), 100.0)
        if out == u or (u > out) != (self.ki_t * e > 0):  # the integral only goes back at a limit
            self.i = new
        return out


def _f(x: float) -> str:
    t = f"{x:.9g}"
    return t + ("f" if "." in t or "e" in t else ".0f")


def source(s: FirmwareSpec) -> str:
    """The whole program in C."""
    ts = s.step_s
    scale, top, times = s.sampling
    pre, pwm_top = s.pwm
    step = {
        "pid": """    float e = TARGET - y;
    if (!started) { last = y; started = 1; }
    d = D_A * d - D_B * (y - last);
    last = y;
    float fresh = integral + KI_T * e;
    float u = KP * e + fresh + d;
    float out = u > 100.0f ? 100.0f : (u < 0.0f ? 0.0f : u);
    if (out == u || ((u > out) != (KI_T * e > 0.0f))) integral = fresh;
    return out;""",
        "switch": """    if (y < TARGET - BAND / 2) on = 1;
    else if (y > TARGET + BAND / 2) on = 0;
    return on ? 100.0f : 0.0f;""",
        "monitor": "    (void)y;\n    return 0.0f;",
    }[s.mode]
    state = {
        "pid": "static float integral, d, last;\nstatic uint8_t started;",
        "switch": "static uint8_t on;",
        "monitor": "",
    }[s.mode]
    reset = {"pid": "integral = d = 0.0f; started = 0;", "switch": "on = 0;", "monitor": ""}[s.mode]
    numbers = {
        "pid": f"""#define TARGET {_f(s.target)}
#define KP     {_f(s.kp)}
#define KI_T   {_f(s.ki * ts)}   /* integral gain times sampling time */
#define D_A    {_f(s.filter_s / (s.filter_s + ts))}   /* filter of the derivative */
#define D_B    {_f(s.kd / (s.filter_s + ts))}""",
        "switch": f"#define TARGET {_f(s.target)}\n#define BAND   {_f(s.band)}",
        "monitor": "",
    }[s.mode]
    low = max(0, int(-(-s.lowest_v * 1024 // 5)))
    high = min(1023, int(s.highest_v * 1024 / 5))
    slow = {64: 4, 256: 6, 1024: 7}[scale]
    broken = "raw < RAW_LOW || raw > RAW_HIGH" if low else "raw > RAW_HIGH"
    return f"""/* Made by VECTOR for an ATmega328P at 16 MHz, reference voltage 5 V.
   Sensor on A0, output on PB1 (pin 9), PB5 is high while a step is calculated, frames on TX.
   Tried on a simulated chip only: begin on the bench with a safe load and an emergency stop. */
#include <avr/interrupt.h>
#include <avr/io.h>
#include <avr/wdt.h>
#include <stdint.h>

{numbers}
#define VOLT      (5.0f / 1024.0f)
#define ZERO_V    {_f(s.zero_v)}
#define PER_VOLT  {_f(s.per_volt)}
#define RAW_LOW   {low}   /* {s.lowest_v:g} V: below, the sensor is broken */
#define RAW_HIGH  {high}   /* {s.highest_v:g} V */
#define REPEATS   {times}
#define PWM_TOP   {pwm_top}U
#define EVERY     {s.every}   /* samples per frame */

static volatile uint8_t due;
{state}
static uint8_t frame[{FRAME}], sent = {FRAME};

ISR(TIMER2_COMPA_vect)
{{
    static uint8_t n;
    if (++n >= REPEATS) {{ n = 0; due++; }}
}}

static uint16_t reading(void)
{{
    ADCSRA |= _BV(ADSC);
    while (ADCSRA & _BV(ADSC)) {{ }}
    return ADC;
}}

static float control(float y)
{{
{step}
}}

static void set_output(float percent)
{{
    uint16_t n = (uint16_t)(percent * ((PWM_TOP + 1.0f) / 100.0f) + 0.5f);
    if (n == 0 || n > PWM_TOP) {{                    /* truly off, truly on: no timer */
        if (n) PORTB |= _BV(PORTB1); else PORTB &= ~_BV(PORTB1);
        TCCR1A = _BV(WGM11);
        return;
    }}
    PORTB &= ~_BV(PORTB1);
    OCR1A = n - 1;
    TCCR1A = _BV(COM1A1) | _BV(WGM11);
}}

static uint16_t crc16(const uint8_t *p, uint8_t n)
{{
    uint16_t c = 0xFFFF;
    while (n--) {{
        c ^= (uint16_t)*p++ << 8;
        for (uint8_t k = 0; k < 8; k++) c = c & 0x8000 ? (c << 1) ^ 0x1021 : c << 1;
    }}
    return c;
}}

static void report(uint8_t state, float y, float percent)
{{
    static uint8_t count;
    union {{ float f; uint8_t b[4]; }} v = {{ y }};
    uint16_t out = (uint16_t)(percent * 100.0f + 0.5f);
    if (sent < {FRAME}) return;   /* the last frame is still on its way */
    frame[0] = 0xAA; frame[1] = 0x55; frame[2] = count++; frame[3] = state;
    for (uint8_t k = 0; k < 4; k++) frame[4 + k] = v.b[k];
    frame[8] = out & 0xFF; frame[9] = out >> 8;
    uint16_t c = crc16(frame + 2, 8);
    frame[10] = c & 0xFF; frame[11] = c >> 8;
    sent = 0;
}}

int main(void)
{{
    wdt_enable(WDTO_500MS);
    DDRB = _BV(DDB1) | _BV(DDB5);
    ADMUX = _BV(REFS0);                                      /* A0 against 5 V */
    ADCSRA = _BV(ADEN) | _BV(ADPS2) | _BV(ADPS1) | _BV(ADPS0);
    ICR1 = PWM_TOP;                                          /* fast PWM on PB1 */
    TCCR1A = _BV(WGM11);
    TCCR1B = _BV(WGM13) | _BV(WGM12) | {SCALES[pre]};
    OCR2A = {top};
    TCCR2A = _BV(WGM21);
    TCCR2B = {slow};                                              /* clock / {scale} */
    TIMSK2 = _BV(OCIE2A);
    UCSR0A = _BV(U2X0);
    UBRR0 = {BAUDS[s.baud]};                                              /* {s.baud} baud */
    UCSR0B = _BV(TXEN0);
    sei();
    uint16_t wait = 1;
    for (;;) {{
        if (sent < {FRAME} && (UCSR0A & _BV(UDRE0))) UDR0 = frame[sent++];
        if (!due) continue;
        due = 0;
        PORTB |= _BV(PORTB5);
        uint16_t raw = reading();
        float y = (raw * VOLT - ZERO_V) * PER_VOLT, out = 0.0f;
        uint8_t broken = {broken};
        if (broken) {{ {reset} }}
        else out = control(y);
        set_output(out);
        PORTB &= ~_BV(PORTB5);
        wdt_reset();                                         /* only a full step feeds it */
        if (EVERY && --wait == 0) {{ wait = EVERY; report(broken, y, out); }}
    }}
}}
"""


def frames(data: bytes) -> tuple[list[tuple[int, int, float, float]], int]:
    """Frames (count, state, reading, output %) in a stream of bytes, and how many bytes belong
    to no good frame."""
    import struct

    out, i, lost = [], 0, 0
    while i < len(data):
        part = data[i : i + FRAME]
        good = len(part) == FRAME and part[:2] == b"\xaa\x55"
        if good and crc16(part[2:10]) == part[10] | part[11] << 8:
            n, state, y, u = struct.unpack("<BBfH", part[2:10])
            out.append((n, state, y, u / 100))
            i += FRAME
        else:
            lost += 1
            i += 1
    return out, lost
