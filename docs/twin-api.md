# Digital-twin WebSocket API (`vector.twin.v1`)

A digital-twin session is a MuJoCo model stepped in real time by an isolated worker process on the
VECTOR server and driven over one WebSocket. It is simulation only: no device, serial port, socket
or file outside the worker's temporary directory is reachable from a session. This serves Directive
#5 item E (R2: control panel → simulated robot over a socket) and Directive #4 capability 6.

Code: `backend/src/vector/api/twin.py` (endpoint), `backend/src/vector/forge/twin.py`
(commands, limits, sessions), `backend/src/vector/forge/twin_worker.py` (the worker),
`frontend/src/twin/` (control panel and client). Tests: `backend/tests/test_forge_twin.py`,
`frontend/src/test/multibody.test.tsx`. Latency script: `scripts/eval/twin_latency.py`.

## Connecting

```
ws://127.0.0.1:8765/api/v1/twin/ws
Sec-WebSocket-Protocol: vector.twin.v1, token.<API token>
```

- The API token is sent as a subprotocol, like the chat socket. It never goes in the URL, so it
  never shows up in logs. Without `vector.twin.v1`, or with a wrong token, the server closes with
  1008 before accepting.
- The usual host and origin checks apply (`api/security.py`).
- If tools are disabled in the profile, the server closes with 1008. If MuJoCo is not installed,
  the server sends `error` with `dependency_unavailable`.

On accept, the server opens a session and sends:

```json
{"type": "ready", "protocol": "vector.twin.v1", "session": "tw_…",
 "presets": ["robot_arm", "double_pendulum", "pendulum", "slider_crank"],
 "limits": {"session_s": 900, "idle_s": 120, "max_commands_per_s": 200, "max_bodies": 40},
 "isolation": {"network": "enforced: …", …}, "engines": {"mujoco": "…"}}
```

## Commands (client → server)

- Every command is one JSON object (one text frame) with a `cmd` field and an optional `id`. The
  `id` is an integer ≥ 0 or a string of up to 40 characters, and the server echoes it.
- Unknown fields are rejected.
- Commands are validated on the server (pydantic) before they reach the worker.

| `cmd` | Fields | Effect |
|---|---|---|
| `load` | exactly one of `preset` (`robot_arm`, `double_pendulum`, `pendulum`, `slider_crank`) or `model` (a `ModelSpec`, the same schema as `forge.multibody`); `params` (≤ 16 numbers, preset options) | Builds and validates the model, asks Guardian (`twin.load`), compiles it in the worker. Replies `loaded`. `robot_arm` is exported from the generic CAD template by `forge.multibody`, with the CAD engine's masses and inertia tensors. |
| `set_target` | `joint` or `actuator`; `value` | Position servo: target in degrees (hinge) or metres (slide). Velocity servo: deg/s or m/s. Motor: torque N·m or force N. Clamped to the actuator's `ctrlrange`. |
| `follow` | `keys` (≤ 200): [{`t` (s, increasing, ≤ 600), `targets` {joint: value}}] | Joint targets over simulated time from now, with a cosine ease between keys, applied by the worker at every physics step (so slow frames or network jitter cannot jerk the servos). Ends one second after the last key; an empty list, `set_target`, `reset` or `load` ends it at once. |
| `set_gains` | `joint` or `actuator`; `kp` (0–1e5), `kv` (0–1e4) | Servo gains, in SI units per radian or metre (N·m/rad, N·m·s/rad). |
| `step` | `n` (1–20 000) | Advances `n` timesteps while paused. |
| `run` | `speed` (0.05–4 × real time), `rate_hz` (30–100, default 50) | Runs against the wall clock and streams telemetry at `rate_hz`. |
| `pause`, `reset`, `get_state` | — | Stop running; return to the model's initial state (servos hold their initial targets); send one telemetry frame. |

A raw MJCF string, a file path or code is never accepted. The model is built from the validated
spec by `vector.forge.multibody.build_mjcf`.

## Events (server → client)

| `type` | Content |
|---|---|
| `ready` | See above |
| `loaded` | `id`, `model`, `joints` [{`name`, `type`, `unit` (deg or m), `range`, `initial`}], `actuators` [{`name`, `joint`, `kind`, `kp`, `kv`, `ctrlrange`}], `geoms` [{`body`, `type`, `size`}], `timestep`, `dof`, `mass_kg` |
| `telemetry` | `seq`, `t` (simulated s), `q`, `qd`, `tau` (joint order of `loaded`, in deg, deg/s and N·m for hinges; m, m/s and N for slides), `tau_max` (largest effort of each joint since the last frame), `follow_s` (time inside a followed study, or null), `ctrl`, `pose` (7 numbers per geom: x y z qw qx qy qz, metres), `running`, `lag`, `ack` (the command ids this frame answers) |
| `error` | `code`, `message` or `detail`, `id` when it answers a command. Codes include `invalid_command`, `rate_limited`, `frame_too_large`, `too_many_sessions`, `approval_required`, `guardian_denied`, `export_failed`, `diverged`, `dependency_unavailable` |
| `closed` / `bye` | `reason`: `idle timeout`, `session time limit`, `worker exited`, `client closed` |

Each accepted command (other than `load`) is answered at once by a telemetry frame whose `ack`
carries its `id`. That frame shows the state after the command. While running, periodic frames
(`ack: []`) arrive at `rate_hz` on their own clock. Ack frames are extra frames and do not shift
that clock. If the worker cannot keep real time (at most 20 000 steps per tick), it re-anchors and
sets `lag: true`. It never skips silently.

## Security and Guardian decision

- **Capability `forge.twin`, risk R1.**
  - Why R1 and not R0 (justification from `guardian/models.py`): a session holds a process and CPU
    for minutes and changes state on a stream of commands, unlike a bounded one-shot computation
    such as `forge.multibody`.
  - Why not higher: there is no device I/O, no network, no file access outside a temporary
    directory, and no code or MJCF from the client.
  - Under the default autonomy (the owner at L3), R1 is allowed and audited. A stricter autonomy
    holds it for approval, and the session then reports `approval_required` with the approval id.
- **Guardian is asked twice:** once per session (`twin.session`) and once per model load
  (`twin.load`, which records the model's name and size).
- **Audit:** `twin.connect` (allowed, refused, or disabled) and `twin.close` (reason, command
  count, model, duration). Cleanup is shielded from cancellation, so the worker never outlives
  the connection.
- **Worker isolation:**
  - Runs as `python -I -m vector.forge.twin_worker` with an empty environment, its own process
    group and a fresh temporary directory.
  - Uses the forge worker's `isolate()`: an empty network namespace where available (otherwise a
    socket tripwire, reported in `ready.isolation`), plus rlimits on address space (1024 MB),
    CPU, file size (16 MB), open files (256) and core dumps (off).
  - Uses `arm()`: an audit hook, with only `numpy` and `mujoco` preloaded. It refuses sockets,
    writes outside the temporary directory, and processes other than the allowlisted solver
    binaries. The hook is a tripwire, not a security boundary; the namespace and rlimits are the
    boundary.
  - The server process never imports MuJoCo.
- **Limits:**

  | Limit | Value |
  |---|---|
  | Live sessions | at most 2 (`too_many_sessions` beyond that) |
  | Lifetime | 900 s |
  | Idle timeout | 120 s without a command |
  | Command rate | 200 commands/s |
  | Frame size | 400 kB |
  | Model size | 40 bodies, 40 actuators, 8 loop closures |
  | `step` | 20 000 steps per command |

## Measured latency and telemetry rate

Measured with `scripts/eval/twin_latency.py`, 2026-12-22:
- real uvicorn server on 127.0.0.1:8791 with a throw-away data directory;
- Python `websockets` client;
- 4-CPU x86_64 container;
- 300 commands, one every 20 ms, while running at 50 Hz;
- latency = command sent → first telemetry frame acknowledging it, at the client. This covers the
  WebSocket, server validation, the pipe to the worker, MuJoCo, and the way back.

Raw results: `docs/verification/d4-twin-latency.json`.

| Preset (command) | Acked | p50 | p95 | p99 | max | Periodic rate | Periodic gap p95 / max | Lag frames |
|---|---|---|---|---|---|---|---|---|
| robot_arm (`set_target`, position servo) | 300/300 | 1.825 ms | 2.369 ms | 2.679 ms | 2.851 ms | 50.00 Hz | 20.56 / 21.51 ms | 0 |
| pendulum (`set_target`, motor) | 300/300 | 1.638 ms | 2.409 ms | 5.324 ms | 9.899 ms | 50.05 Hz | — / 25.25 ms | 0 |
| double_pendulum (`get_state`, unactuated) | 300/300 | 1.523 ms | 3.847 ms | 5.790 ms | 10.173 ms | 50.03 Hz | 22.49 / 34.61 ms | 0 |
| slider_crank (`set_target`, velocity servo) | 300/300 | 2.059 ms | 2.829 ms | 3.568 ms | 6.369 ms | 50.04 Hz | 20.99 / 24.60 ms | 0 |

- Opening a session (connect → `ready`) took 0.83–0.87 s; that is the worker start.
- Loading `robot_arm` took 4.1 s, because the CAD export runs in the forge worker. The textbook
  presets loaded in 0.14–0.19 s.
- Counting the ack frames, clients received about 97.5 frames/s.
- An earlier run, before ack frames stopped resetting the periodic clock, gave 44 Hz periodic
  with gaps up to 103 ms. That was fixed in the worker. The numbers above are after the fix.
- The browser panel measures the same quantity live (p50/p95 and frame rate in its status line).
- These are loopback numbers on one machine. Over a real network, add the network round trip.

## Using it

- **HUD:** Preview → "Multibody motion and digital twin" → "Open the digital-twin control panel".
  Start a session, pick a model, Load, then Run. Drag a joint slider; set servo gains. The live
  view and the 10 s plot follow the telemetry.
- **Script:**

  ```python
  import json, websockets
  async with websockets.connect(url, subprotocols=["vector.twin.v1", f"token.{token}"]) as ws:
      await ws.recv()                                   # ready
      await ws.send(json.dumps({"cmd": "load", "preset": "robot_arm", "id": 1}))
      await ws.send(json.dumps({"cmd": "run", "id": 2}))
      await ws.send(json.dumps({"cmd": "set_target", "joint": "upper_arm", "value": 45, "id": 3}))
  ```
