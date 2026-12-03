import json
from pathlib import Path

import pytest

from vector.cli import main


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["version"]) == 0
    assert capsys.readouterr().out.strip().startswith("0.1.0")


def test_doctor_passes_in_clean_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("VECTOR_DATA_DIR", str(tmp_path / "data"))
    code = main(["--profile", "test", "doctor", "--json"])
    report = json.loads(capsys.readouterr().out)
    failed = [c for c in report["checks"] if c["status"] == "FAIL"]
    assert code == 0 and report["ok"] and not failed


def test_doctor_detects_tampered_audit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from vector.guardian import AuditLog

    data = tmp_path / "data"
    monkeypatch.setenv("VECTOR_DATA_DIR", str(data))
    log = AuditLog(data / "audit.db")
    log.append("a", "b", "ok")
    log._conn.executescript("DROP TRIGGER audit_no_update; UPDATE audit_event SET outcome='x';")
    log.close()
    assert main(["--profile", "test", "doctor"]) == 1
    assert "audit_chain" in capsys.readouterr().out


def test_config_error_exit_code(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("VECTOR_HOST", "0.0.0.0")
    assert main(["doctor"]) == 2
    assert "loopback" in capsys.readouterr().err


def test_db_commands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data = tmp_path / "data"
    monkeypatch.setenv("VECTOR_DATA_DIR", str(data))
    base = ["--profile", "test", "db"]

    from vector.persistence.migrator import discover

    latest = len(discover())
    assert main([*base, "status"]) == 0
    assert json.loads(capsys.readouterr().out)["pending"] == list(range(1, latest + 1))
    assert main([*base, "check"]) == 1  # not migrated yet
    capsys.readouterr()
    assert main([*base, "migrate"]) == 0
    assert f"schema_version={latest}" in capsys.readouterr().out
    assert main([*base, "check"]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True

    # Downgrades drop data, so they need explicit confirmation.
    assert main([*base, "migrate", "--target", "0"]) == 2
    capsys.readouterr()

    assert main([*base, "backup"]) == 0
    backup = Path(capsys.readouterr().out.strip())
    assert backup.is_file()
    assert main([*base, "verify-backup", str(backup)]) == 0
    capsys.readouterr()
    assert main([*base, "backups"]) == 0
    assert str(backup) in capsys.readouterr().out

    assert main([*base, "restore", str(backup)]) == 2  # needs --yes
    assert main([*base, "restore", str(backup), "--yes"]) == 0
    assert "previous database kept at" in capsys.readouterr().out
    assert list(data.glob("vector.db.replaced-*"))

    assert main([*base, "migrate", "--target", "0", "--yes"]) == 0
    out = capsys.readouterr().out
    assert "down 0001" in out and "backup:" in out


def test_db_reports_corruption(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data = tmp_path / "data"
    data.mkdir()
    (data / "vector.db").write_bytes(b"garbage" * 1000)
    monkeypatch.setenv("VECTOR_DATA_DIR", str(data))
    assert main(["--profile", "test", "db", "check"]) == 1
    assert "damaged" in capsys.readouterr().err
    assert main(["--profile", "test", "doctor"]) == 1
    assert "database" in capsys.readouterr().out
