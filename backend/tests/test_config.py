from pathlib import Path

import pytest

from vector.kernel.config import PROFILES, ConfigError, load_profile_yaml, load_settings


def test_defaults_are_safe(tmp_path: Path) -> None:
    s = load_settings(data_dir=str(tmp_path))
    assert s.profile == "edge-lite"
    assert s.host == "127.0.0.1"
    assert s.allow_remote is False
    assert s.max_heavy_jobs == 1
    assert s.resolved_workspace_roots == ((tmp_path / "workspace").resolve(),)


def test_every_profile_loads(tmp_path: Path) -> None:
    for profile in PROFILES:
        s = load_settings(profile=profile, data_dir=str(tmp_path))
        assert s.profile == profile


def test_profile_values_apply_and_env_overrides(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert load_settings(profile="cloud-full", data_dir=str(tmp_path)).max_heavy_jobs == 8
    monkeypatch.setenv("VECTOR_MAX_HEAVY_JOBS", "3")
    assert load_settings(profile="cloud-full", data_dir=str(tmp_path)).max_heavy_jobs == 3


def test_env_selects_profile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VECTOR_PROFILE", "hybrid")
    s = load_settings(data_dir=str(tmp_path))
    assert s.profile == "hybrid" and s.max_heavy_jobs == 2


def test_dotenv_file_is_read(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("VECTOR_PORT=9100\n")
    assert load_settings(data_dir=str(tmp_path)).port == 9100


def test_unknown_profile_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        load_settings(profile="nope", data_dir=str(tmp_path))
    with pytest.raises(ConfigError):
        load_profile_yaml("nope")


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.10", "example.com"])
def test_non_loopback_requires_explicit_opt_in(tmp_path: Path, host: str) -> None:
    with pytest.raises(ConfigError, match="loopback"):
        load_settings(host=host, data_dir=str(tmp_path))
    assert load_settings(host=host, allow_remote=True, data_dir=str(tmp_path)).host == host


@pytest.mark.parametrize("host", ["127.0.0.1", "::1", "localhost", "penguin.linux.test"])
def test_loopback_hosts_accepted(tmp_path: Path, host: str) -> None:
    assert load_settings(host=host, data_dir=str(tmp_path)).host == host


def test_budget_consistency(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        load_settings(budget_daily_usd=50, budget_monthly_usd=30, data_dir=str(tmp_path))


def test_privileged_port_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        load_settings(port=80, data_dir=str(tmp_path))


def test_ensure_directories_private(tmp_path: Path) -> None:
    s = load_settings(data_dir=str(tmp_path / "d"))
    s.ensure_directories()
    assert (tmp_path / "d" / "workspace").is_dir()
    assert oct((tmp_path / "d").stat().st_mode & 0o777) == "0o700"


def test_settings_are_immutable(tmp_path: Path) -> None:
    s = load_settings(data_dir=str(tmp_path))
    with pytest.raises(Exception):  # noqa: B017 - pydantic frozen error
        s.port = 9999  # type: ignore[misc]


def test_codespaces_host_only_when_trusted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CODESPACE_NAME", "fuzzy-train-abc123")
    monkeypatch.setenv("GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN", "app.github.dev")
    untrusted = load_settings(data_dir=str(tmp_path))
    assert untrusted.codespaces_host() is None
    assert not any("github.dev" in h for h in untrusted.allowed_hosts)
    trusted = load_settings(data_dir=str(tmp_path), trust_codespaces_proxy=True)
    host = "fuzzy-train-abc123-8765.app.github.dev"
    assert trusted.codespaces_host() == host
    assert host in trusted.allowed_hosts
    assert f"https://{host}" in trusted.allowed_origins


@pytest.mark.parametrize("name", ["evil.com/x", "a b", "UPPER", ""])
def test_codespaces_host_rejects_malformed_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    monkeypatch.setenv("CODESPACE_NAME", name)
    monkeypatch.setenv("GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN", "app.github.dev")
    assert (
        load_settings(data_dir=str(tmp_path), trust_codespaces_proxy=True).codespaces_host() is None
    )
