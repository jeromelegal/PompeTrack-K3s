from __future__ import annotations

import json
import stat
import zipfile
from pathlib import Path

import pytest

from utils.zip_utils import extract_wmedf_package


def _write_zip(path: Path, members: dict[str, bytes | str]) -> Path:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, value in members.items():
            archive.writestr(name, value)
    return path


def test_extract_raw_package_selects_matching_therapy_log_and_richest_events(tmp_path: Path) -> None:
    source = _write_zip(tmp_path / "raw.zip", {
        "recordings/session.wmedf": b"raw signal bytes",
        "recordings/event-old.xml": "<Events><RespEvent id='1'/></Events>",
        "recordings/events.xml": "<Events><RespEvent id='1'/><RespEvent id='2'/></Events>",
        "recordings/therapy.log.1": "Starting storing EDF in file: /other/other.wmedf\n",
        "recordings/therapy.log.2": "Starting storing EDF in file: /recordings/session.wmedf\n",
        "recordings/statistic.proto": b"proto bytes",
        "device.xml": "<Device><Device_sn>VNI-42</Device_sn></Device>",
    })

    package = extract_wmedf_package(source, tmp_path / "extracted")

    assert package.kind == "raw"
    assert package.wmedf_path is not None
    assert package.wmedf_path.read_bytes() == b"raw signal bytes"
    assert package.events_path is not None
    assert package.events_path.read_text() == "<Events><RespEvent id='1'/><RespEvent id='2'/></Events>"
    assert package.therapy_log_path is not None
    assert "session.wmedf" in package.therapy_log_path.read_text()
    assert package.statistic_path is not None
    assert package.statistic_path.read_bytes() == b"proto bytes"
    assert b"VNI-42" in (package.device_xml or b"")


def test_extract_decoded_package_reads_json_events_and_device_xml(tmp_path: Path) -> None:
    summary = {"summary": {"duration_seconds": 3600}}
    manifest = {"session_id": "a" * 64}
    source = _write_zip(tmp_path / "decoded.zip", {
        "export/summary.json": json.dumps(summary),
        "export/manifest.json": json.dumps(manifest),
        "export/events.json": json.dumps([{"event_id": "101"}]),
        "export/device.xml": "<Device><Device_sn>VNI-42</Device_sn></Device>",
        "export/signals.parquet": b"parquet bytes",
    })

    package = extract_wmedf_package(source, tmp_path / "decoded")

    assert package.kind == "decoded"
    assert package.summary == summary
    assert package.manifest == manifest
    assert package.events == [{"event_id": "101"}]
    assert b"VNI-42" in (package.device_xml or b"")


@pytest.mark.parametrize("member", ["../escape.txt", "/absolute.txt", "nested/../../escape.txt"])
def test_rejects_unsafe_zip_member_paths(tmp_path: Path, member: str) -> None:
    source = _write_zip(tmp_path / "unsafe.zip", {member: b"data"})

    with pytest.raises(ValueError, match="Chemin d'entrée ZIP invalide"):
        extract_wmedf_package(source, tmp_path / "extracted")


def test_rejects_symbolic_link_members(tmp_path: Path) -> None:
    source = tmp_path / "symlink.zip"
    link = zipfile.ZipInfo("device.xml")
    link.create_system = 3
    link.external_attr = (stat.S_IFLNK | 0o777) << 16
    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr(link, "target.xml")

    with pytest.raises(ValueError, match="Lien symbolique interdit"):
        extract_wmedf_package(source, tmp_path / "extracted")


def test_rejects_archive_with_multiple_wmedf_files(tmp_path: Path) -> None:
    source = _write_zip(tmp_path / "multiple.zip", {
        "one.wmedf": b"one",
        "two.wmedf": b"two",
    })

    with pytest.raises(ValueError, match="exactement un fichier WMEDF"):
        extract_wmedf_package(source, tmp_path / "extracted")


def test_rejects_invalid_decoded_json(tmp_path: Path) -> None:
    source = _write_zip(tmp_path / "invalid-json.zip", {
        "summary.json": b"{not json}",
        "manifest.json": b"{}",
    })

    with pytest.raises(ValueError, match="JSON WMEDF invalide"):
        extract_wmedf_package(source, tmp_path / "extracted")
