# Smart home (foundations)

Catalogue items: `smarthome.devices.model`, `smarthome.devices.control`,
`guardian.policy.smarthome` (all M0 in the registry; this work proposes M2 "started" — the
registry entry is updated at integration).

Owner rules this follows: **no real household device is controlled without the owner's explicit
authorization**, and **sensitive actions use Guardian authorization**. Guardian stays the only
decision point: the home package never decides whether a command may run.

## What works

| Piece | Where | Real? |
|---|---|---|
| Device model: rooms, devices, capabilities (switch, dimmer %, thermostat setpoint °C, lock, cover position %, sensor readings with units), typed states, safety classes | `vector/home/model.py` | yes (pure data) |
| Registry, state history (last 500 per device), command log, automations in SQLite | `vector/home/repository.py`, migration `9001_home` | yes |
| Home Assistant REST adapter: `GET /api/config`, `GET /api/states`, `GET /api/states/<id>`, `POST /api/services/<domain>/<service>`, bearer token | `vector/home/home_assistant.py` | real protocol; tested against a local fake HA server, **not yet against a physical hub** |
| Virtual home | `vector/home/simulator.py` | **a simulator** — labelled `simulated: true` with a notice on every device and every API response |
| Tools `home.list`, `home.status`, `home.command` through ToolService + Guardian | `vector/tools/home.py` | yes |
| REST API under `/api/v1/home` | `vector/api/home.py` | yes |

Supported Home Assistant domains: `light` (on/off, brightness), `switch` (outlet/switch),
`climate` (setpoint, heat/off), `lock`, `cover` (position or open/close), `sensor` (°C, °F→°C,
%, W, kW→W, kWh, Wh→kWh, lx, ppm, hPa) and `binary_sensor`. Other domains, text sensors and
unknown units are skipped, never guessed. A hub in °F is detected from `/api/config` and
converted both ways.

## Safety classes and Guardian

| Device | Class default |
|---|---|
| light, sensor | low |
| switch, outlet, appliance, thermostat, heater, lock, cover | high |

The owner may raise a device to `high` (`PATCH /home/devices/{id}`); lowering below the class
default is refused.

Capabilities (added to Guardian's catalogue):

| Capability | Risk | Added to a call when |
|---|---|---|
| `home.read` | R0 | every read (`home.list`, `home.status`) |
| `home.control` | R1 | every command, scope `<adapter>:<device id>` |
| `home.control_sensitive` | R4 | **every real device**, and every high-risk device class even on the simulator |
| `home.automation` | R4 | the command is an action of a stored automation |
| `net.fetch` | R2 | the adapter contacts the hub (scope: hub host) |

Guardian's policy asks for approval for anything R4, for every actor including the owner. So:

* real device (any class): **always approval**;
* simulator, high-risk class (lock, thermostat, blind, kettle): **always approval**;
* simulator light: runs within the actor's autonomy (owner L3, agents L1: allowed, R1);
* automation action (any device): **always approval**.

The approval is bound to the exact execution (tool, version, arguments digest, execution id), is
single use, and nothing reaches the adapter before it is consumed.

## Command path

1. `POST /api/v1/home/commands {"device_id": ..., "action": ..., "value": ...}` →
   `home.command` proposal.
2. Schema validation, then validation **against the device's capabilities** (range, step,
   capability present) while resolving scopes: an invalid command is refused before Guardian.
3. Guardian decision: `completed` (low-risk simulator), or `awaiting_approval` with an
   `approval_id`.
4. The owner approves `POST /api/v1/guardian/approvals/{approval_id} {"approve": true}` and runs
   it `POST /api/v1/home/commands/{execution_id}/execute`.
5. The service re-validates, reads the state *before*, sends the command, then **reads back**
   every 0.25 s for up to 6 s: `verification` is `verified` or `unverified` (with the reason and
   the number of reads). Never assumed.
6. Stored: before/verify states, the command row (outcome verified/unverified/failed), the
   tool execution and its events. Audited: Guardian's `authorize:`, `approval.resolve`,
   `approval.consume:`, `execute:home.command`, and `home.device.command` (device id, action,
   adapter, simulated, outcome). The token never appears in any record.

A denied approval leaves the device untouched and writes no command row.

From the conversation: the Core recognises commands such as "turn on the living room light"
or "شغّل ضوء الصالة", resolves the device against `home.list` with rules and submits the same
`home.command` (see [core.md](core.md#engine-selection-coreengines)); Guardian decides exactly as
above, and an ambiguous target is answered with a question, never a guess.

## Other endpoints

* `GET /home` — adapters, counts, `automation_scheduler_enabled: false`.
* `GET /home/devices` — registry with the last stored state (no device contacted).
* `GET /home/devices/{id}/history`, `GET /home/commands`.
* `POST /home/status {"device_ids": [...]}` — `home.status` (live read, recorded).
* `POST /home/sync {"adapter": "home_assistant"}` — `home.list` with refresh (discovers devices).
* Automations: `GET/POST /home/automations`, `DELETE /home/automations/{id}`,
  `POST /home/automations/{id}/evaluate` (read-only trigger check),
  `POST /home/automations/{id}/run` (proposes every action; each waits for approval).

## Automations

A rule is a trigger (`manual`, `time` `HH:MM`, or `state` comparison on a device field) and up to
10 actions. **Scheduled execution is disabled** (`SCHEDULER_ENABLED = False`) and there is no
scheduler: nothing runs by itself. Turning that on would need a standing-approval design that does
not exist; it must not be added by bypassing Guardian.

## Configuration (`kernel/config.py`)

| Setting | Type | Default | Meaning |
|---|---|---|---|
| `home_simulator_enabled` | bool | `true` | register the virtual home |
| `home_assistant_url` | str \| None | `None` | e.g. `http://homeassistant.local:8123` |
| `home_assistant_token` | SecretStr \| None | `None` | long-lived access token; env `VECTOR_HOME_ASSISTANT_TOKEN` or the encrypted vault (listed in `SECRET_FIELDS`) |

The hub's host is the
only host its `WebClient` may reach (an allowlist of one, which also permits its LAN address and
port). Redirects are refused so the token cannot follow one.

## Verification

`backend/tests/test_home.py` (10 tests): model validation (units, ranges, steps, safety floor,
read-back rules); simulator physics against the analytic solution
`T(t) = Ts + (T0 − Ts)·e^(−t/τ)` (gap halves after τ·ln 2, no overshoot, decay to ambient), lock
transition, cover speed, kettle auto-off; HA adapter against a local fake HA server (state
parsing, unit conversion incl. °F, exact service-call bodies, bearer header, wrong token refused
without leaking it, non-allowlisted host never contacted); approval required for a real light with
no POST before approval; simulator lock waits for approval, denial changes nothing; read-back
verified after retries and `unverified` for a device that ignores the call; invalid commands
refused before Guardian; automation actions always need approval; registry and owner edits
persist across restart; the REST flow end to end.

## Limits (honest)

* Not tested against a physical Home Assistant instance or real devices.
* Home Assistant areas (rooms) are not available over REST; HA devices start without a room and
  the owner assigns one.
* No WebSocket/event subscription: states are read on request only.
* HA over plain `http` on the LAN sends the token unencrypted on that network; prefer `https`.
* The simulator's physics are deliberately simple (first-order thermal model, constant-speed
  cover, fixed lock motor time).
* No frontend workspace yet.
