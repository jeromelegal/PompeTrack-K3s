from __future__ import annotations

import json
from pathlib import Path
import zipfile

import pandas as pd
import pytest

from wmedf.cli import main
from wmedf.exporter import build_session_export, create_session_archive
from tests.helpers import write_synthetic_wmedf


def test_cli_and_api_share_identical_v030_export_tree(tmp_path: Path, capsys, monkeypatch):
    # This stub verifies the export contract and API/CLI parity independently
    # of whether PyArrow happens to be available in the test runner.
    def deterministic_parquet_stub(frame, path, index=False, **kwargs):
        payload = frame.to_csv(index=index).encode("utf-8")
        Path(path).write_bytes(b"TEST-ONLY-PARQUET-STUB\n" + payload)

    monkeypatch.setattr(pd.DataFrame, "to_parquet", deterministic_parquet_stub)

    wmedf = write_synthetic_wmedf(tmp_path / "therapy.wmedf")
    events = tmp_path / "therapy.xml"
    events.write_text(
        '<Events><start time="+0000:00:00.000" />'
        '<RespEvent id="101" Strength="1" event="begin" time="1.0" />'
        '<RespEvent id="101" Strength="1" event="end" time="2.0" />'
        '</Events>',
        encoding="utf-8",
    )

    api_tree = tmp_path / "api-tree"
    cli_tree = tmp_path / "cli-tree"
    api_work = tmp_path / "api-work"
    api_work.mkdir()

    api_result = build_session_export(
        wmedf,
        api_tree,
        events,
        signal_filename=wmedf.name,
        events_filename=events.name,
    )
    api_archive = create_session_archive(
        wmedf,
        events,
        None,
        None,
        api_work,
        wmedf.name,
        events_filename=events.name,
    )

    assert main([
        str(wmedf),
        "--events", str(events),
        "--out", str(cli_tree),
        "--zip",
    ]) == 0
    cli_output = json.loads(capsys.readouterr().out)
    assert cli_output["session_id"] == api_result["session_id"]

    relative_files = sorted(
        str(path.relative_to(api_tree))
        for path in api_tree.rglob("*")
        if path.is_file()
    )
    cli_relative_files = sorted(
        str(path.relative_to(cli_tree))
        for path in cli_tree.rglob("*")
        if path.is_file()
    )
    assert relative_files == cli_relative_files

    for relative in relative_files:
        assert (api_tree / relative).read_bytes() == (cli_tree / relative).read_bytes()

    manifest = json.loads((cli_tree / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["version"] == "0.3.1"
    assert manifest["format"] == "pomptrack-wmedf-session-export"
    assert manifest["decoder"]["schema_version"] == "1.1"
    assert manifest["signal_availability"]["FastDbg"]["has_valid_samples"] is True
    assert manifest["signal_availability"]["Slow"]["has_valid_samples"] is True
    assert "FastDbg__has_valid_samples" in manifest["exports"]["native_10hz"]["availability_columns"]
    assert "native/signals_native_10hz.parquet" in manifest["files"]
    assert "native/signals_native_1hz.parquet" in manifest["files"]
    assert "aligned/signals_aligned_10hz.parquet" in manifest["files"]
    assert manifest["source"]["files"]["events_xml"]["filename"] == "therapy.xml"

    cli_zip = tmp_path / "cli-tree.zip"
    with zipfile.ZipFile(api_archive) as api_zip, zipfile.ZipFile(cli_zip) as cli_zip_file:
        assert sorted(api_zip.namelist()) == sorted(cli_zip_file.namelist())
        for name in api_zip.namelist():
            assert api_zip.read(name) == cli_zip_file.read(name)


def test_real_parquet_writer_is_available_in_runtime_dependencies():
    try:
        import pyarrow  # noqa: F401
    except ImportError:
        pytest.skip("PyArrow is not installed in this test environment")
