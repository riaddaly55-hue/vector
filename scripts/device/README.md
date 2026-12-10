# Reference-device harness (the owner's Chromebook)

These scripts measure the **P gates** of `docs/capability-quality-gates.md` on the reference Chromebook.
Until a P gate has run there, nothing is called "verified on the Chromebook", and every number from another
machine is labelled "development machine".

| Gate | What | Status |
|---|---|---|
| P-1 | Home-screen cold start: first Orb frame ≤ 2.0 s; JavaScript bytes parsed; WebGL2 and WebGPU recorded | Ready |
| P-2 | Orb frame times at the display's native resolution for 60 s; tab memory ≤ 300 MB | Ready to collect. Its thresholds apply to the motion tiers (Day 2); on Day 1 the Orb is still, so the run measures the renderer's full redraw ("static-redraw") |
| P-3 | Voice on the device | Arrives with the voice integration (Day 3 onwards); not active |

## What runs where

- **The probe** is part of the HUD. It runs in ChromeOS Chrome and loads only when the address contains
  `?bench=p1` or `?bench=p2`, and only after the first Orb frame is on screen, so it cannot change what it
  measures. It reads the browser's own timing and graphics information. It needs no permission, opens no
  camera or microphone, and sends nothing anywhere: you download the result as a JSON file.
- **`summarise.py`** runs in the Linux container (Python 3, standard library). It applies the thresholds
  and prints a table. It evaluates a gate only for results measured in ChromeOS, so a development machine
  can never produce a device claim.
- **`selftest.cjs`** runs only on a development machine (Playwright). It checks that the probe works; its
  numbers are never device results.

## Before measuring

1. Update and build the HUD:

   ```bash
   git pull && (cd frontend && pnpm install --frozen-lockfile && pnpm build)
   ```

2. Start V.E.C.T.O.R.: `cd backend && uv run vector serve` (it serves the build from step 1).
3. Record the Linux side (CPU model, cores, memory, Crostini):

   ```bash
   cd backend && uv run vector doctor --json > ~/Downloads/vector-device-doctor.json
   ```

4. Find the HUD token: `cat "$(cd backend && uv run vector token-path)"`.
5. Plug in the charger, close other apps and tabs, and keep the display at its default size
   (Settings ▸ Device ▸ Displays). The probe records the screen size and pixel ratio.

## P-1: cold start (3 runs)

1. Close every Incognito window, then open a new one (Ctrl+Shift+N). An Incognito window starts with an
   empty cache, which makes the load a cold start.
2. Open `http://localhost:8765/?bench=p1#token=<token>` and do not touch anything.
3. When the panel at the bottom left says "P-1 done", press **Download JSON**.
4. Close the Incognito window. Repeat twice more.

## P-2: frame times and memory (1 run)

1. Open `http://localhost:8765/?bench=p2#token=<token>`. The run lasts 60 s; for a longer one, open
   `http://localhost:8765/?bench=p2&seconds=120#token=<token>`.
2. Press **Start**. The page goes full screen and redraws the Orb at the display's native resolution.
   Do not touch anything until it leaves full screen.
3. Within 10 seconds, open Task Manager (Search+Esc) and note the **Memory footprint** of the
   V.E.C.T.O.R. tab.
4. Press **Download JSON**.

## Summarise

```bash
python3 scripts/device/summarise.py ~/Downloads/vector-device-p1-*.json ~/Downloads/vector-device-p2-*.json --task-manager-mb <MB>
```

Each file is judged on the gate it was saved for: P-1 only on the cold-start runs above, P-2 only on its frame
run. Paste the table into the day's verification document, or send the JSON files and `vector-device-doctor.json`.
The files contain the browser's user agent, the GPU name, the CPU thread count and approximate memory. They
contain no personal data, but whether they are committed is the owner's decision.

## Development self-test

```bash
(cd frontend && pnpm build) && node scripts/device/selftest.cjs
```

It loads both probes in headless Chromium with SwiftShader (software GL), checks that the JSON is complete
and that the probe makes no API or WebSocket request, and prints a summary marked "NOT a device measurement".
