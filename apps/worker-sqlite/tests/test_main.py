import asyncio
from datetime import datetime
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import main


def test_root_returns_ready_message():
    assert main.root() == {"message": "Sqlite worker ready."}


def test_healthz_returns_status_and_iso_timestamp():
    result = asyncio.run(main.healthz())

    assert result["status"] == "ok"
    assert datetime.fromisoformat(result["time"]).tzinfo is not None


def test_run_worker_sqlite_returns_subprocess_output(monkeypatch):
    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(returncode=0, stdout="pipeline complete", stderr="")

    monkeypatch.setattr(main.subprocess, "run", fake_run)

    result = main.run_worker_sqlite(device={"device": "unit-test"})

    assert result == {"status": "success", "output": "pipeline complete"}
    assert calls == [
        (
            ["python", "extract_spirometry.py"],
            {"capture_output": True, "text": True},
        )
    ]


def test_run_worker_sqlite_reports_subprocess_failure(monkeypatch):
    monkeypatch.setattr(
        main.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(
            returncode=1, stdout="", stderr="invalid database"
        ),
    )

    with pytest.raises(HTTPException) as exc_info:
        main.run_worker_sqlite(device={"device": "unit-test"})

    assert exc_info.value.status_code == 500
    assert "invalid database" in exc_info.value.detail


def test_run_worker_sqlite_reports_subprocess_exception(monkeypatch):
    def fail_run(*args, **kwargs):
        raise OSError("python executable missing")

    monkeypatch.setattr(main.subprocess, "run", fail_run)

    with pytest.raises(HTTPException) as exc_info:
        main.run_worker_sqlite(device={"device": "unit-test"})

    assert exc_info.value.status_code == 500
    assert "python executable missing" in exc_info.value.detail
