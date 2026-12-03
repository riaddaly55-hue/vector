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
