"""Encrypted secrets vault (Guardian).

Provider keys and proxy credentials can be kept in ``<data_dir>/secrets.vault`` instead of a
plain ``.env`` file. Each value is encrypted with AES-256-GCM; the associated data binds it to
this vault and its name, so a ciphertext copied to another name or vault does not decrypt.

The 256-bit master key is generated once and stored in the **operating system keyring** (Secret
Service on Linux, Keychain on macOS, Credential Locker on Windows), never on disk next to the
vault. Without the optional ``vault`` extra or a usable keyring backend the vault reports itself
unavailable and the gateway keeps reading keys from the environment only. If the vault file exists
but its master key is missing from the keyring, the vault is ``locked``: it is never re-keyed
silently, because that would make the stored secrets unrecoverable.

Precedence: a key set in the environment or ``.env`` wins over the vault. Values never appear in
errors, logs, audit records or API responses; only names do.
"""

from __future__ import annotations

import base64
import importlib
import importlib.util
import json
import os
import secrets
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import SecretStr

from vector.kernel.config import SECRET_FIELDS, Settings

VAULT_FILENAME = "secrets.vault"
FORMAT = "vector.vault.v1"
KEYRING_SERVICE = "vector-secrets-vault"
MAX_VALUE = 4096


class VaultError(Exception):
    def __init__(self, code: str, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def extra_installed() -> bool:
    return all(importlib.util.find_spec(m) is not None for m in ("cryptography", "keyring"))


class SecretsVault:
    def __init__(self, path: Path, *, backend: Any = None) -> None:
        self.path = path
        self._backend = backend
        self._lock = threading.Lock()

    # ---- availability ----------------------------------------------------------------------
    def _keyring(self) -> Any:
        if self._backend is not None:
            return self._backend
        kr: Any = importlib.import_module("keyring")
        return kr.get_keyring()

    def _unavailable(self) -> str | None:
        needed = ("cryptography",) if self._backend is not None else ("cryptography", "keyring")
        if any(importlib.util.find_spec(m) is None for m in needed):
            return "unavailable: install the vault extra (cryptography, keyring)"
        backend = self._keyring()
        if type(backend).__module__.startswith("keyring.backends.fail") or (
            getattr(backend, "priority", 1) <= 0
        ):
            return "unavailable: no operating-system keyring backend is available"
        return None

    def status(self) -> dict[str, Any]:
        why = self._unavailable()
        out: dict[str, Any] = {
            "available": why is None,
            "detail": why or "available",
            "path": str(self.path),
            "names": [],
            "allowed_names": sorted(SECRET_FIELDS),
        }
        if why is not None:
            return out
        out["backend"] = type(self._keyring()).__name__
        if self.path.exists():
            data = self._read()
            out["names"] = sorted(data["entries"])
            if self._master(data["vault_id"], create=False) is None:
                out["available"] = False
                out["detail"] = "locked: the master key is not in the operating-system keyring"
        return out

    # ---- storage ---------------------------------------------------------------------------
    def _read(self) -> dict[str, Any]:
        try:
            data: dict[str, Any] = json.loads(self.path.read_text("utf-8"))
        except (OSError, ValueError) as exc:
            raise VaultError("corrupt", "the vault file cannot be read", 500) from exc
        if data.get("format") != FORMAT or not isinstance(data.get("entries"), dict):
            raise VaultError("corrupt", "the vault file has an unknown format", 500)
        return data

    def _write(self, data: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=1, sort_keys=True)
        os.replace(tmp, self.path)
        os.chmod(self.path, 0o600)

    def _master(self, vault_id: str, *, create: bool) -> bytes | None:
        backend = self._keyring()
        stored = backend.get_password(KEYRING_SERVICE, vault_id)
        if stored:
            key = base64.b64decode(stored)
            if len(key) != 32:
                raise VaultError("locked", "the keyring entry for this vault is not a valid key")
            return key
        if not create:
            return None
        key = secrets.token_bytes(32)
        backend.set_password(KEYRING_SERVICE, vault_id, base64.b64encode(key).decode())
        return key

    def _open(self, *, create: bool) -> tuple[dict[str, Any], bytes]:
        why = self._unavailable()
        if why is not None:
            raise VaultError("unavailable", why, 503)
        if self.path.exists():
            data = self._read()
            key = self._master(data["vault_id"], create=False)
            if key is None:
                raise VaultError(
                    "locked", "the master key for this vault is not in the operating-system keyring"
                )
            return data, key
        if not create:
            raise VaultError("not_found", "no vault exists yet", 404)
        data = {"format": FORMAT, "vault_id": f"vault-{uuid.uuid4().hex}", "entries": {}}
        key = self._master(data["vault_id"], create=True)
        assert key is not None
        return data, key

    @staticmethod
    def _aad(vault_id: str, name: str) -> bytes:
        return f"{FORMAT}:{vault_id}:{name}".encode()

    @staticmethod
    def _check_name(name: str) -> None:
        if name not in SECRET_FIELDS:
            raise VaultError(
                "invalid_name",
                f"unknown secret name {name!r}; allowed: {sorted(SECRET_FIELDS)}",
                422,
            )

    # ---- operations ------------------------------------------------------------------------
    def set(self, name: str, value: str) -> None:
        self._check_name(name)
        value = value.strip()
        if not value or len(value) > MAX_VALUE or any(c in value for c in "\r\n\x00"):
            raise VaultError("invalid_value", "the value is empty, too long or multi-line", 422)
        with self._lock:
            data, key = self._open(create=True)
            aesgcm: Any = importlib.import_module("cryptography.hazmat.primitives.ciphers.aead")
            nonce = secrets.token_bytes(12)
            ct = aesgcm.AESGCM(key).encrypt(
                nonce, value.encode(), self._aad(data["vault_id"], name)
            )
            data["entries"][name] = {
                "nonce": base64.b64encode(nonce).decode(),
                "ciphertext": base64.b64encode(ct).decode(),
                "updated_at": datetime.now(UTC).isoformat(timespec="seconds"),
            }
            self._write(data)

    def get(self, name: str) -> SecretStr | None:
        self._check_name(name)
        with self._lock:
            if not self.path.exists():
                return None
            data, key = self._open(create=False)
            aesgcm: Any = importlib.import_module("cryptography.hazmat.primitives.ciphers.aead")
            entry = data["entries"].get(name)
            if entry is None:
                return None
            try:
                plain = aesgcm.AESGCM(key).decrypt(
                    base64.b64decode(entry["nonce"]),
                    base64.b64decode(entry["ciphertext"]),
                    self._aad(data["vault_id"], name),
                )
            except Exception as exc:  # InvalidTag: tampered, moved or wrong key
                raise VaultError(
                    "tampered", f"the vault entry {name!r} failed authentication", 500
                ) from exc
            return SecretStr(plain.decode())

    def delete(self, name: str) -> bool:
        self._check_name(name)
        with self._lock:
            if not self.path.exists():
                return False
            data, _ = self._open(create=False)
            if data["entries"].pop(name, None) is None:
                return False
            self._write(data)
            return True

    def names(self) -> list[str]:
        if not self.path.exists():
            return []
        return sorted(self._read()["entries"])

    def apply(self, settings: Settings) -> tuple[Settings, list[str]]:
        """``settings`` with every vault secret the environment did not already set; returns
        the names taken from the vault. Never raises: an unavailable or locked vault leaves the
        settings as they are (the status endpoint says why)."""
        try:
            if self._unavailable() is not None or not self.path.exists():
                return settings, []
            update: dict[str, SecretStr] = {}
            for name in self.names():
                if name in SECRET_FIELDS and getattr(settings, name, None) is None:
                    value = self.get(name)
                    if value is not None:
                        update[name] = value
        except VaultError:
            return settings, []
        if not update:
            return settings, []
        return settings.model_copy(update=update), sorted(update)
