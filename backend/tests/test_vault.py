"""Secrets vault: encryption at rest, OS-keyring master key, tamper and lock handling, env
precedence, owner-only audited API. Uses an in-memory keyring backend (no OS keyring in CI).
Needs the ``vault`` extra; without it only the "unavailable" behaviour is checked."""

from __future__ import annotations

import json
import stat
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from vector.api.app import build_context, create_app
from vector.guardian.vault import KEYRING_SERVICE, SecretsVault, VaultError, extra_installed
from vector.kernel.config import Settings

needs_extra = pytest.mark.skipif(not extra_installed(), reason="vault extra not installed")
KEY = "sk-test-0123456789abcdefghij"


class MemoryKeyring:
    priority = 1

    def __init__(self) -> None:
        self.store: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, user: str) -> str | None:
        return self.store.get((service, user))

    def set_password(self, service: str, user: str, value: str) -> None:
        self.store[(service, user)] = value


class FailKeyring:
    priority = 0

    def get_password(self, service: str, user: str) -> str | None:
        raise AssertionError("must not be called")


@pytest.fixture
def ring() -> MemoryKeyring:
    return MemoryKeyring()


def test_without_a_keyring_backend_the_vault_is_unavailable_and_settings_unchanged(
    tmp_path: Path,
) -> None:
    v = SecretsVault(tmp_path / "s.vault", backend=FailKeyring())
    st = v.status()
    assert not st["available"] and "keyring" in st["detail"]
    with pytest.raises(VaultError) as e:
        v.set("anthropic_api_key", KEY)
    assert e.value.code == "unavailable"
    s = Settings(data_dir=tmp_path)
    assert v.apply(s) == (s, [])


@needs_extra
def test_values_are_encrypted_at_rest_and_the_key_lives_only_in_the_keyring(
    tmp_path: Path, ring: MemoryKeyring
) -> None:
    path = tmp_path / "s.vault"
    v = SecretsVault(path, backend=ring)
    v.set("openai_compat_api_key", KEY)
    raw = path.read_bytes()
    assert KEY.encode() not in raw
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    data = json.loads(raw)
    (master,) = ring.store.values()
    assert master not in raw.decode()  # the master key is never written next to the vault
    assert list(ring.store) == [(KEYRING_SERVICE, data["vault_id"])]
    got = v.get("openai_compat_api_key")
    assert got is not None and got.get_secret_value() == KEY
    assert KEY not in repr(got)
    assert v.status()["names"] == ["openai_compat_api_key"]
    assert v.delete("openai_compat_api_key") and v.get("openai_compat_api_key") is None


@needs_extra
def test_tampered_or_moved_ciphertext_is_refused(tmp_path: Path, ring: MemoryKeyring) -> None:
    path = tmp_path / "s.vault"
    v = SecretsVault(path, backend=ring)
    v.set("web_proxy_username", "alice")
    data = json.loads(path.read_text())
    # moving a ciphertext to another name: the associated data no longer matches
    data["entries"]["web_proxy_password"] = data["entries"]["web_proxy_username"]
    path.write_text(json.dumps(data))
    with pytest.raises(VaultError) as e:
        v.get("web_proxy_password")
    assert e.value.code == "tampered" and "alice" not in e.value.message


@needs_extra
def test_a_vault_whose_master_key_is_missing_is_locked_never_rekeyed(
    tmp_path: Path, ring: MemoryKeyring
) -> None:
    path = tmp_path / "s.vault"
    SecretsVault(path, backend=ring).set("anthropic_api_key", KEY)
    other = MemoryKeyring()  # e.g. the vault file copied to another machine
    v = SecretsVault(path, backend=other)
    assert v.status()["detail"].startswith("locked")
    for op in (lambda: v.get("anthropic_api_key"), lambda: v.set("anthropic_api_key", "x")):
        with pytest.raises(VaultError) as e:
            op()
        assert e.value.code == "locked"
    assert other.store == {}  # nothing was generated
    assert v.apply(Settings(data_dir=tmp_path))[1] == []


@needs_extra
def test_names_and_values_are_validated(tmp_path: Path, ring: MemoryKeyring) -> None:
    v = SecretsVault(tmp_path / "s.vault", backend=ring)
    for name, value in (
        ("github_token", KEY),
        ("anthropic_api_key", " "),
        ("anthropic_api_key", "a\nb"),
    ):
        with pytest.raises(VaultError) as e:
            v.set(name, value)
        assert e.value.status == 422


@needs_extra
def test_the_environment_wins_and_the_vault_fills_the_rest(
    tmp_path: Path, ring: MemoryKeyring
) -> None:
    v = SecretsVault(tmp_path / "s.vault", backend=ring)
    v.set("anthropic_api_key", "from-vault-a")
    v.set("openai_compat_api_key", "from-vault-b")
    s = Settings(data_dir=tmp_path, anthropic_api_key="from-env")  # type: ignore[arg-type]
    merged, names = v.apply(s)
    assert names == ["openai_compat_api_key"]
    assert merged.anthropic_api_key is not None
    assert merged.anthropic_api_key.get_secret_value() == "from-env"
    assert merged.openai_compat_api_key is not None
    assert merged.openai_compat_api_key.get_secret_value() == "from-vault-b"


@pytest.fixture
def app_rig(
    tmp_path: Path, ring: MemoryKeyring
) -> Iterator[tuple[TestClient, Any, dict[str, str]]]:
    s = Settings(data_dir=tmp_path, profile="test")
    ctx = build_context(s)
    ctx.vault = SecretsVault(tmp_path / "secrets.vault", backend=ring)
    with TestClient(create_app(s, ctx), base_url="http://127.0.0.1:8765") as c:
        yield c, ctx, {"Authorization": f"Bearer {ctx.token}"}
    ctx.close()


@needs_extra
def test_vault_api_is_owner_only_audited_by_name_and_never_returns_values(
    app_rig: tuple[TestClient, Any, dict[str, str]],
) -> None:
    c, ctx, auth = app_rig
    assert c.get("/api/v1/vault").status_code == 401
    assert c.put("/api/v1/vault/anthropic_api_key", json={"value": KEY}).status_code == 401
    r = c.put("/api/v1/vault/anthropic_api_key", headers=auth, json={"value": KEY})
    assert r.status_code == 200, r.text
    assert r.json()["restart_required"] is True and KEY not in r.text
    st = c.get("/api/v1/vault", headers=auth)
    assert KEY not in st.text
    assert st.json()["names"] == ["anthropic_api_key"]
    assert st.json()["in_use"]["anthropic_api_key"] == "stored, restart to use"
    bad = c.put("/api/v1/vault/github_token", headers=auth, json={"value": KEY})
    assert bad.status_code == 422
    assert c.delete("/api/v1/vault/anthropic_api_key", headers=auth).status_code == 200
    assert c.delete("/api/v1/vault/anthropic_api_key", headers=auth).status_code == 404
    entries = [e for e in ctx.guardian.audit.recent(50) if e.action.startswith("vault.")]
    assert sorted((e.action, e.outcome) for e in entries) == [
        ("vault.delete", "ok"),
        ("vault.delete", "refused"),
        ("vault.set", "ok"),
        ("vault.set", "refused"),
    ]
    assert all(KEY not in json.dumps(e.payload) for e in entries)


@needs_extra
def test_after_a_restart_the_gateway_uses_the_stored_key(
    tmp_path: Path, ring: MemoryKeyring, monkeypatch: pytest.MonkeyPatch
) -> None:
    import keyring

    SecretsVault(tmp_path / "secrets.vault", backend=ring).set("openai_compat_api_key", KEY)
    monkeypatch.setattr(keyring, "get_keyring", lambda: ring)
    ctx = build_context(Settings(data_dir=tmp_path, profile="test"))
    try:
        assert ctx.vault_loaded == ("openai_compat_api_key",)
        assert ctx.settings.openai_compat_api_key is not None
        assert ctx.settings.openai_compat_api_key.get_secret_value() == KEY
    finally:
        ctx.close()
