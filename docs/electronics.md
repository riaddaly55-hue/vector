# Electronics lab: circuits, boards, firmware

Open "electronics lab" in the HUD, or ask in chat. Everything is simulated; nothing is measured, ordered or flashed.

## Circuit (`forge.circuit`)

One part per line: name, nodes, value. Node `0` is ground. The first letter says what the part is.

| Line | Part |
|---|---|
| `R1 a b 1k 0.5` | resistor, bearing 0.5 W (0.25 W when not given) |
| `C1 a b 100u 16 esr=0.05`, `L1 a b 47u 5 dcr=0.03` | capacitor with its voltage, coil with its current |
| `V1 plus minus 12`, `… sine 1 1k`, `… pulse 0 5 20k 0.5`, `… step 0 5 1m` | source; `I1` for a current |
| `D1 anode cathode 1N4148` | also 1N4007, 1N5819, MBR1045, led_red, led_white, zener5v1 |
| `Q1 collector base emitter 2N3904`, `M1 drain gate source nmos_logic` | also 2N3906, pmos_logic |
| `S1 a b 100k 0.42` | ideal switch: rate and duty |
| `U1 out plus minus opamp gbw=1M rail=12` | operational amplifier |

ngspice calculates the course over time, the frequency response or the direct current. Then VECTOR checks:

- the wiring before the run: ground, open ends, nodes without a way to ground, sources against each other;
- the same run with finer steps or tighter limits (within 1 %); sharp resonances get more points at the peak and its edges;
- whether it has settled, judged by whole periods; if not, the run is made longer. The ripple is that of one period;
- circuits of R, L, C, sources and switches with a second solver of its own (within 1 %); for diodes, transistors and
  amplifiers only ngspice calculates, and the answer says so;
- power given and taken (within 3 %, when the circuit has settled);
- every part against its limits.

In chat: "Simulate this circuit: V1 in 0 12; R1 in out 1k; R2 out 0 2k", "RC low-pass filter at 1 kHz".

## Circuit board (`forge.board`)

The same text gives a two-layer board: footprints, placement, traces as wide as the simulated currents need (IPC-2221), ground
area below, mounting holes, Gerber and drill files in one zip, and a parts list. An ideal source becomes a terminal; an ideal
switch is refused. **The finished files are read again** and checked on their own: every net in one piece, no two nets
touching, 0.2 mm between copper, 0.4 mm to the edge, rings of 0.15 mm, warming of the traces and of the short ways to ground. Plus, cathode and pin 1 are marked on the board. "Make a PCB for this circuit: …"

Not checked: interference, resistance and inductance of the traces, heat of the parts on the board, whether a footprint fits
the part you buy. Up to 60 parts, two layers, 250 mm.

## Firmware (`forge.firmware`)

A C program for an ATmega328P (the chip of the Arduino Uno): PID controller, on/off with a band, or readings only. It samples
on a timer, checks the sensor voltage, switches off on a broken sensor, has a watchdog and sends frames with a checksum.
avr-gcc compiles it with all warnings as errors, and the machine code runs on a simulated chip (simavr) wired to a first-order
machine. Checked: size, time per step, steady rate, output against the same controller in double precision, broken sensor,
frames, pulses, and whether the machine holds its target after a disturbance. "Write firmware that holds a motor at 1500 rpm."

Not covered: other chips, noise, real drivers. Try it on the bench with a safe load and an emergency stop first.

## References

| Case | Reference | VECTOR | Off by |
|---|---|---|---|
| RC low-pass 1 kΩ, 100 nF, corner | 1/(2πRC) = 1591.5 Hz | 1591.3 Hz | −0.02 % |
| Inverting amplifier ×10, low gain | 20 dB | 19.999 dB | −0.001 dB |
| The same, corner with 1 MHz gain-bandwidth | 1 MHz / 11 = 90.9 kHz | 90.4 kHz | −0.5 % |
| Trace width for 1 A and 3 A, 10 K, 1 oz | 0.30 and 1.37 mm (IPC-2221 tables) | 0.30 and 1.37 mm | within 0.03 mm |
| Copper area of 4 boards, 8 copper files | gerbv's picture, counted in pixels | reader of VECTOR | 0 to 1.0 % |
| Checksum of the frames, "123456789" | 0x29B1 (CRC-16/CCITT-FALSE) | 0x29B1 | none |

28 step-down converters (5 to 95 % duty, 20 to 500 kHz, 1 to 100 Ω) were tried in a row: all were solved.
Diode, transistor and amplifier models hold typical values typed from memory of data sheets, not of a measured part.

**Licence note.** simavr is, as far as known here, under the GPL 3; VECTOR loads it as a library in its sandbox, while ngspice and
avr-gcc run as programs of their own. This matters only if VECTOR is ever passed on to others; then simavr should become a
separate program too.
