"""Home Assistant REST adapter (real protocol, real devices).

Endpoints used (Home Assistant REST API, ``Authorization: Bearer <long-lived access token>``):

* ``GET  /api/config`` — the hub's unit system (temperatures may be in °F; converted to °C).
* ``GET  /api/states`` — every entity; supported domains become devices.
* ``GET  /api/states/<entity_id>`` — read-back of one entity.
* ``POST /api/services/<domain>/<service>`` with a JSON body ``{"entity_id": ..., ...}``.

The HTTP transport is injected (``HttpTransport``): in the gateway it is the Guardian-era
``WebClient`` with its SSRF rules, and the hub's host must be on the owner's allowlist. The
token is held as ``SecretStr``; it is put in the request header and nowhere else (not in errors,
logs, audit records or responses). Redirects are never followed, so the token cannot travel to
another host.

Supported domains: ``light``, ``switch``, ``climate``, ``lock``, ``cover``, ``sensor``,
``binary_sensor``. Anything else is ignored (reported as ``skipped``).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import quote, urlsplit

from pydantic import SecretStr, ValidationError

from vector.home.adapters import AdapterKind, Discovered
from vector.home.model import (
    Capability,
    Command,
    Device,
    DeviceClass,
    DeviceState,
    HomeError,
    Reading,
    Unit,
)

ADAPTER = "home_assistant"
DOMAINS = ("light", "switch", "climate", "lock", "cover", "sensor", "binary_sensor")
ENTITY = r"^[a-z_]+\.[a-z0-9_]+$"
MAX_ENTITIES = 2000


@dataclass(frozen=True)
class HttpResponse:
    status: int
    content_type: str
    body: bytes


class HttpTransport(Protocol):
    def request(
        self, method: str, url: str, *, headers: dict[str, str], body: bytes | None = None
    ) -> HttpResponse: ...


def f_to_c(f: float) -> float:
    return (f - 32.0) * 5.0 / 9.0


def c_to_f(c: float) -> float:
    return c * 9.0 / 5.0 + 32.0


def _num(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return None
    return None


SENSOR_UNITS: dict[str, tuple[Unit, float]] = {
    "°C": ("°C", 1.0),
    "%": ("%", 1.0),
    "W": ("W", 1.0),
    "kW": ("W", 1000.0),
    "kWh": ("kWh", 1.0),
    "Wh": ("kWh", 0.001),
    "lx": ("lx", 1.0),
    "ppm": ("ppm", 1.0),
    "hPa": ("hPa", 1.0),
}


class HomeAssistantAdapter:
    name = ADAPTER
    kind: AdapterKind = "home_assistant"
    simulated = False
    real = True

    def __init__(self, base_url: str, token: SecretStr, transport: HttpTransport) -> None:
        parts = urlsplit(base_url.strip())
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise HomeError("invalid_config", "home_assistant_url must be http(s)://host[:port]")
        if parts.username or parts.password or parts.query or parts.fragment:
            raise HomeError(
                "invalid_config", "home_assistant_url must not contain credentials or a query"
            )
        self.base = base_url.strip().rstrip("/")
        self.host = parts.hostname.lower()
        self._token = token
        self._transport = transport
        self._fahrenheit: bool | None = None

    def __repr__(self) -> str:  # never shows the token
        return f"HomeAssistantAdapter({self.base!r})"

    # ---- HTTP ------------------------------------------------------------------------------

    def _call(self, method: str, path: str, payload: dict[str, Any] | None = None) -> Any:
        headers = {
            "Authorization": f"Bearer {self._token.get_secret_value()}",
            "Accept": "application/json",
        }
        body = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(payload, separators=(",", ":")).encode()
        resp = self._transport.request(method, self.base + path, headers=headers, body=body)
        if resp.status in (401, 403):
            raise HomeError("unauthorized", "Home Assistant refused the access token", status=502)
        if resp.status == 404:
            raise HomeError("not_found", f"Home Assistant has no {path}", status=404)
        if resp.status == 400:
            raise HomeError("hub_rejected", "Home Assistant rejected the request", status=502)
        if resp.status != 200 and resp.status != 201:
            raise HomeError("hub_error", f"Home Assistant answered HTTP {resp.status}", status=502)
        try:
            return json.loads(resp.body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise HomeError(
                "malformed_response", "Home Assistant sent invalid JSON", status=502
            ) from exc

    def _uses_fahrenheit(self) -> bool:
        if self._fahrenheit is None:
            cfg = self._call("GET", "/api/config")
            unit = ""
            if isinstance(cfg, dict) and isinstance(cfg.get("unit_system"), dict):
                unit = str(cfg["unit_system"].get("temperature", ""))
            self._fahrenheit = unit == "°F"
        return self._fahrenheit

    # ---- port ------------------------------------------------------------------------------

    def describe(self) -> dict[str, object]:
        return {
            "name": self.name,
            "kind": self.kind,
            "simulated": False,
            "real": True,
            "base_url": self.base,
            "host": self.host,
        }

    def health(self) -> tuple[str, list[str]]:
        return "available", [f"configured for {self.host} (contacted only by an approved call)"]

    def network_host(self) -> str | None:
        return self.host

    def discover(self) -> list[Discovered]:
        data = self._call("GET", "/api/states")
        if not isinstance(data, list):
            raise HomeError("malformed_response", "/api/states is not a list", status=502)
        fahrenheit = self._uses_fahrenheit()
        out: list[Discovered] = []
        for entity in data[:MAX_ENTITIES]:
            if not isinstance(entity, dict):
                continue
            try:
                found = parse_entity(entity, fahrenheit=fahrenheit)
            except (ValidationError, ValueError, HomeError):
                continue  # malformed or out-of-range entity: skipped, never guessed
            if found is not None:
                out.append(found)
        return out

    def read(self, device: Device) -> DeviceState:
        self._own(device)
        entity = self._call("GET", f"/api/states/{quote(device.external_id, safe='._')}")
        if not isinstance(entity, dict):
            raise HomeError("malformed_response", "entity state is not an object", status=502)
        try:
            found = parse_entity(entity, fahrenheit=self._uses_fahrenheit())
        except (ValidationError, ValueError) as exc:
            raise HomeError("malformed_response", "entity state is invalid", status=502) from exc
        if found is None:
            raise HomeError("unsupported_device", f"{device.external_id} is not supported")
        return found.state

    def apply(self, device: Device, command: Command) -> None:
        self._own(device)
        domain, service, data = service_call(device, command, fahrenheit=self._uses_fahrenheit())
        self._call("POST", f"/api/services/{domain}/{service}", data)

    def _own(self, device: Device) -> None:
        if device.adapter != ADAPTER:
            raise HomeError("wrong_adapter", f"{device.id} is not a Home Assistant device")


# ---- protocol mapping (pure; tested directly) --------------------------------------------


def service_call(
    device: Device, command: Command, *, fahrenheit: bool = False
) -> tuple[str, str, dict[str, Any]]:
    """(domain, service, JSON body) for a validated command."""
    entity = device.external_id
    domain = entity.split(".", 1)[0]
    a, v = command.action, command.value
    body: dict[str, Any] = {"entity_id": entity}
    if domain == "climate":
        if a == "set_setpoint" and v is not None:
            body["temperature"] = round(c_to_f(v), 1) if fahrenheit else v
            return domain, "set_temperature", body
        if a in ("turn_on", "turn_off"):
            body["hvac_mode"] = "heat" if a == "turn_on" else "off"
            return domain, "set_hvac_mode", body
    elif domain in ("light", "switch"):
        if a == "set_brightness" and v is not None and domain == "light":
            if v == 0:
                return domain, "turn_off", body
            body["brightness_pct"] = round(v)
            return domain, "turn_on", body
        if a in ("turn_on", "turn_off"):
            return domain, a, body
    elif domain == "lock" and a in ("lock", "unlock"):
        return domain, a, body
    elif domain == "cover":
        if a == "set_position" and v is not None:
            body["position"] = round(v)
            return domain, "set_cover_position", body
        if a == "open":
            return domain, "open_cover", body
        if a == "close":
            return domain, "close_cover", body
    raise HomeError("unsupported_command", f"{entity} cannot {a}", status=422)


def parse_entity(entity: dict[str, Any], *, fahrenheit: bool = False) -> Discovered | None:
    """A Home Assistant state object as a device and its state (None: unsupported domain)."""
    entity_id = str(entity.get("entity_id", ""))
    domain, _, obj = entity_id.partition(".")
    if domain not in DOMAINS or not obj:
        return None
    raw = str(entity.get("state", ""))
    attrs = entity.get("attributes") or {}
    if not isinstance(attrs, dict):
        attrs = {}
    name = str(attrs.get("friendly_name") or entity_id)[:120] or entity_id
    available = raw not in ("unavailable", "unknown", "")

    def temp(value: Any) -> float | None:
        n = _num(value)
        if n is None:
            return None
        return round(f_to_c(n), 2) if fahrenheit else n

    caps: list[Capability]
    state: DeviceState
    if domain == "light":
        modes = attrs.get("supported_color_modes") or []
        dimmable = "brightness" in attrs or any(m != "onoff" for m in modes if isinstance(m, str))
        caps = [Capability(kind="switch")]
        if dimmable:
            caps.append(Capability(kind="dimmer", min=0, max=100, step=1, unit="%"))
        level = _num(attrs.get("brightness"))
        state = DeviceState(
            available=available,
            on=(raw == "on") if available else None,
            brightness_pct=round(level / 255 * 100, 1)
            if (dimmable and level is not None and raw == "on")
            else (0.0 if dimmable and raw == "off" else None),
        )
        cls = DeviceClass.LIGHT
    elif domain == "switch":
        caps = [Capability(kind="switch")]
        state = DeviceState(available=available, on=(raw == "on") if available else None)
        cls = DeviceClass.OUTLET if attrs.get("device_class") == "outlet" else DeviceClass.SWITCH
    elif domain == "climate":
        lo = temp(attrs.get("min_temp")) or 7.0
        hi = temp(attrs.get("max_temp")) or 35.0
        lo, hi = max(lo, -10.0), min(hi, 40.0)
        caps = [
            Capability(kind="switch"),
            Capability(kind="thermostat", min=round(lo, 1), max=round(hi, 1), unit="°C"),
        ]
        action = attrs.get("hvac_action")
        state = DeviceState(
            available=available,
            on=(raw != "off") if available else None,
            setpoint_c=temp(attrs.get("temperature")),
            temperature_c=temp(attrs.get("current_temperature")),
            hvac_action=action if action in ("heating", "idle", "off") else None,
        )
        cls = DeviceClass.THERMOSTAT
    elif domain == "lock":
        caps = [Capability(kind="lock")]
        lock = (
            raw if raw in ("locked", "unlocked", "locking", "unlocking", "jammed", "open") else None
        )
        state = DeviceState(available=available, lock=lock)
        cls = DeviceClass.LOCK
    elif domain == "cover":
        pos = _num(attrs.get("current_position"))
        caps = [
            Capability(kind="cover", min=0, max=100, step=1, unit="%", positionable=pos is not None)
        ]
        cover = raw if raw in ("open", "closed", "opening", "closing", "stopped") else None
        state = DeviceState(available=available, position_pct=pos, cover=cover)
        cls = DeviceClass.COVER
    else:  # sensor / binary_sensor
        key = str(attrs.get("device_class") or obj)[:40]
        key = "".join(ch if ch.isalnum() else "_" for ch in key) or "value"
        readings: dict[str, Reading] = {}
        if domain == "binary_sensor":
            if available:
                readings[key] = Reading(value=raw == "on")
        else:
            unit_raw = str(attrs.get("unit_of_measurement") or "")
            n = _num(raw)
            if unit_raw == "°F" and n is not None:
                readings[key] = Reading(value=round(f_to_c(n), 2), unit="°C")
            elif unit_raw in SENSOR_UNITS and n is not None:
                unit, factor = SENSOR_UNITS[unit_raw]
                readings[key] = Reading(value=n * factor, unit=unit)
            elif n is None and available:
                return None  # text sensors are not supported
            elif n is not None:
                return None  # unknown unit: skipped rather than mislabelled
        caps = [Capability(kind="sensor", readings=(key,))]
        state = DeviceState(available=available, readings=readings)
        cls = DeviceClass.SENSOR
    device = Device(
        id=f"ha.{entity_id}",
        adapter=ADAPTER,
        external_id=entity_id,
        name=name,
        device_class=cls,
        capabilities=tuple(caps),
    )
    return Discovered(device, state)
