from __future__ import annotations

import hashlib
import zipfile
from pathlib import Path

import pytest

from pipeline import _is_timezone_aware, _listed_object_names, _object_names, _process_zip_object
from pipeline import _sha256_file
from utils.zip_utils import WmedfPackage


SESSION_ID = "d" * 64
DECODED_BYTES = b"decoded archive fixture"


class FakeFHIRClient:
    def __init__(self) -> None:
        self.reads = []
        self.created = []
        self.provenance_resources = []

    def read(self, resource_type: str, resource_id: str) -> dict:
        self.reads.append((resource_type, resource_id))
        return {"resourceType": resource_type, "id": resource_id}

    def conditional_create(self, resource: dict) -> str:
        self.created.append(resource)
        return f"{resource['resourceType'].lower()}-{len(self.created)}"

    def upsert_provenance(self, resource: dict) -> str:
        self.provenance_resources.append(resource)
        return "provenance-1"


def _raw_archive(path: Path) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("device.wmedf", b"raw signal bytes")
        archive.writestr("device.xml", "<Device><Device_sn>VNI-42</Device_sn><Device_type_str>VENT 40</Device_type_str></Device>")
    return path


def _decoded_package() -> WmedfPackage:
    return WmedfPackage(
        kind="decoded",
        summary={
            "summary": {
                "session_metadata": {
                    "device_therapy_start_datetime": "2026-10-12T21:00:00Z",
                    "device_therapy_end_datetime": "2026-10-13T05:00:00Z",
                    "recorded_duration_seconds": 28800,
                    "boundary_source": "therapy_log",
                },
                "event_summary": {"ahi_per_hour": 1.5, "ahi_event_count": 12},
            }
        },
        manifest={
            "session_id": SESSION_ID,
            "source": {"sha256": SESSION_ID},
            "decoder": {"version": "0.3.1", "schema_version": "2"},
        },
        events=[],
    )


def _prepare_pipeline_case(tmp_path: Path, monkeypatch):
    raw_zip = _raw_archive(tmp_path / "raw.zip")
    temp = tmp_path / "worker-temp"
    temp.mkdir()
    monkeypatch.setattr("pipeline.temp_root", lambda: temp)
    monkeypatch.setattr("pipeline.PATIENT_ID", "patient-1")
    monkeypatch.setattr("pipeline.CONFIGURED_DEVICE_ID", "")

    def fake_download(bucket, object_name, destination, **kwargs):
        Path(destination).write_bytes(raw_zip.read_bytes())
        return Path(destination).stat().st_size

    def fake_decode(package, destination):
        destination.write_bytes(DECODED_BYTES)
        assert package.wmedf_path is not None
        return _decoded_package()

    monkeypatch.setattr("pipeline.download_object_to_path", fake_download)
    monkeypatch.setattr("pipeline._save_decoded_zip", fake_decode)
    uploads = []
    moves = []
    monkeypatch.setattr(
        "pipeline.upload_object_into_bucket",
        lambda *args, **kwargs: uploads.append((args, kwargs)) or object(),
    )
    monkeypatch.setattr(
        "pipeline.move_object",
        lambda **kwargs: moves.append(kwargs) or {"ok": True},
    )
    return raw_zip, uploads, moves


@pytest.mark.parametrize("already_uploaded", [False, True])
def test_process_zip_persists_decoded_export_and_links_fhir_resources(
    tmp_path: Path, monkeypatch, already_uploaded: bool,
) -> None:
    raw_zip, uploads, moves = _prepare_pipeline_case(tmp_path, monkeypatch)
    source_sha = _sha256_file(raw_zip)
    decoded_sha = hashlib.sha256(DECODED_BYTES).hexdigest()
    decoded_name = f"wmedf-decoded-{source_sha}-{decoded_sha}.zip"
    existing = {decoded_name} if already_uploaded else set()
    client = FakeFHIRClient()

    result = _process_zip_object(client, "raw-session.zip", existing)

    device = next(resource for resource in client.created if resource["resourceType"] == "Device")
    document = next(resource for resource in client.created if resource["resourceType"] == "DocumentReference")
    statement = next(resource for resource in client.created if resource["resourceType"] == "DeviceUseStatement")
    observations = [resource for resource in client.created if resource["resourceType"] == "Observation"]
    assert device["identifier"][0]["value"] == "VNI-42"
    assert len(document["content"]) == 2
    assert document["content"][1]["attachment"]["url"].endswith(decoded_name)
    assert statement["timingPeriod"] == {
        "start": "2026-10-12T21:00:00Z", "end": "2026-10-13T05:00:00Z",
    }
    assert len(observations) == 2
    assert result["observations_created_or_reused"] == 2
    assert result["provenance_id"] == "provenance-1"
    assert len(client.provenance_resources) == 1
    assert moves == [{
        "object_name": "raw-session.zip", "source_bucket": "raw-wmedf",
        "destination_bucket": "processed-fhir", "scope": "wmedf:fhir",
    }]
    if already_uploaded:
        assert uploads == []
    else:
        assert uploads[0][0][0].endswith("decoded.zip")
        assert uploads[0][1]["object_name"] == decoded_name
        assert uploads[0][1]["scope"] == "wmedf:fhir"
        assert decoded_name in existing


def test_object_listing_filters_zip_names_and_accepts_common_response_shapes() -> None:
    payload = {"objects": [
        "session.zip", {"name": "second.ZIP"}, {"key": "notes.txt"}, {"object_name": "third.zip"},
    ]}

    assert _listed_object_names(payload) == ["notes.txt", "second.ZIP", "session.zip", "third.zip"]
    assert _object_names(payload) == ["second.ZIP", "session.zip", "third.zip"]


@pytest.mark.parametrize("value,expected", [
    ("2026-10-12T21:00:00Z", True),
    ("2026-10-12T21:00:00+02:00", True),
    ("2026-10-12T21:00:00", False),
    ("not-a-date", False),
    (None, False),
])
def test_timezone_check_does_not_invent_timezone(value, expected: bool) -> None:
    assert _is_timezone_aware(value) is expected
