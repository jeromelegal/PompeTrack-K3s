from __future__ import annotations

import math

import pytest

from fhir_custom.device import device_details_from_xml, to_fhir_device
from fhir_custom.deviceusestatement import to_fhir_deviceusestatement
from fhir_custom.documentreference import to_fhir_documentreference
from fhir_custom.observation import build_event_observations, build_summary_observations
from fhir_custom.provenance import build_provenance
from fhir_custom.terminology import build_code_systems


SESSION_ID = "a" * 64


def test_device_builder_maps_serial_model_manufacturer_and_firmware() -> None:
    details = device_details_from_xml(b"""<Device>
      <Device_sn>VNI-42</Device_sn><Device_branding_str>Example</Device_branding_str>
      <Device_type_str>VENT 40</Device_type_str><Device_fw>3.9</Device_fw>
    </Device>""")

    resource = to_fhir_device(details, "patient-1")

    assert resource["resourceType"] == "Device"
    assert resource["identifier"][0]["value"] == "VNI-42"
    assert resource["patient"]["reference"] == "Patient/patient-1"
    assert resource["manufacturer"] == "Example"
    assert resource["model"] == "VENT 40"
    assert resource["version"][0]["value"] == "3.9"


def test_device_builder_rejects_missing_serial_number() -> None:
    with pytest.raises(ValueError, match="Device_sn"):
        device_details_from_xml(b"<Device><Device_type>VENT</Device_type></Device>")


def test_device_use_statement_preserves_zoned_period_and_source_times() -> None:
    resource = to_fhir_deviceusestatement({
        "patient_id": "patient-1",
        "device_id": "device-1",
        "session_id": SESSION_ID,
        "documentreference_id": "document-1",
        "period_start": "2026-10-12T21:00:00+02:00",
        "period_end": "2026-10-13T05:30:00+02:00",
        "recorded_start": "2026-10-12T19:00:00",
        "recorded_duration_seconds": 30600,
        "boundary_source": "therapy_log",
    })

    assert resource["timingPeriod"] == {
        "start": "2026-10-12T21:00:00+02:00",
        "end": "2026-10-13T05:30:00+02:00",
    }
    assert resource["identifier"][0]["value"] == SESSION_ID
    assert resource["device"]["reference"] == "Device/device-1"
    assert any(ext["url"].endswith("wmedf-recorded-start") for ext in resource["extension"])


@pytest.mark.parametrize(
    ("start", "end"),
    [("2026-10-12T21:00:00", "2026-10-13T05:30:00Z"),
     ("2026-10-13T05:30:00Z", "2026-10-12T21:00:00Z")],
)
def test_device_use_statement_rejects_naive_or_reversed_period(start: str, end: str) -> None:
    raw = {
        "patient_id": "patient-1", "device_id": "device-1", "session_id": SESSION_ID,
        "documentreference_id": "document-1", "period_start": start, "period_end": end,
    }

    with pytest.raises(ValueError):
        to_fhir_deviceusestatement(raw)


def test_document_reference_links_original_and_decoded_archives() -> None:
    resource = to_fhir_documentreference({
        "patient_id": "patient-1",
        "zip_sha256": "b" * 64,
        "zip_name": "source.zip",
        "object_url": "https://files/source.zip",
        "zip_size_bytes": 100,
        "decoded_archive": {
            "name": "wmedf-decoded.zip",
            "object_url": "https://files/decoded.zip",
            "sha256": "c" * 64,
            "size_bytes": 200,
        },
    })

    assert resource["subject"]["reference"] == "Patient/patient-1"
    assert resource["identifier"][0]["value"] == "b" * 64
    assert [item["attachment"]["url"] for item in resource["content"]] == [
        "https://files/source.zip", "https://files/decoded.zip",
    ]
    assert resource["content"][1]["attachment"]["size"] == 200
    assert resource["extension"][0]["valueString"] == "c" * 64


def test_document_reference_requires_decoded_archive_fields() -> None:
    with pytest.raises(ValueError, match="decoded_archive"):
        to_fhir_documentreference({
            "patient_id": "patient-1", "zip_sha256": "b" * 64,
            "zip_name": "source.zip", "object_url": "https://files/source.zip",
            "decoded_archive": {"name": "decoded.zip"},
        })


def test_summary_observations_publish_only_valid_signal_statistics_and_finite_values() -> None:
    summary = {
        "summary": {
            "duration_seconds": 3600,
            "event_summary": {"ahi_per_hour": 2.0, "ahi_event_count": 2, "sel_per_hour": math.inf},
            "signals": {
                "Airway Pressure": {"min": 4, "median": 6, "p95": 8, "max": 9},
                "Patient Flow": {"min": 1, "median": 2, "p95": 3, "max": 4},
            },
        }
    }
    manifest = {
        "session_id": SESSION_ID,
        "signal_availability": {
            "Airway Pressure": {"status": "available", "has_valid_samples": True, "valid_sample_count": 42},
            "Patient Flow": {"status": "no_valid_samples", "has_valid_samples": False, "valid_sample_count": 0},
        },
        "signal_calibration": [{"label": "Airway Pressure", "unit": "cmH2O"}],
    }

    observations = build_summary_observations(
        summary_document=summary, manifest=manifest, patient_id="patient-1", device_id="device-1",
        documentreference_id="document-1", deviceusestatement_id="session-1",
        effective_period={"start": "2026-10-12T19:00:00Z", "end": "2026-10-13T03:00:00Z"},
    )

    codes = {obs["code"]["coding"][0]["code"]: obs for obs in observations}
    assert set(codes) == {"ahi-per-hour", "ahi-event-count", "airway-pressure-min",
                          "airway-pressure-median", "airway-pressure-p95", "airway-pressure-max"}
    assert codes["airway-pressure-min"]["valueQuantity"]["code"] == "cm[H2O]"
    assert codes["airway-pressure-min"]["effectivePeriod"]["start"] == "2026-10-12T19:00:00Z"
    assert all(obs["subject"]["reference"] == "Patient/patient-1" for obs in observations)


def test_summary_observations_require_session_identifier() -> None:
    with pytest.raises(ValueError, match="session_id"):
        build_summary_observations(
            summary_document={}, manifest={}, patient_id="patient-1", device_id="device-1",
            documentreference_id="document-1", deviceusestatement_id="session-1", effective_period=None,
        )


def test_event_observations_keep_unknown_codes_uninterpreted_and_naive_time_as_string() -> None:
    observations = build_event_observations(
        events=[{
            "event_id": "999", "pairing_status": "unpaired", "start_seconds": 12,
            "duration_seconds": 5, "start_timestamp": "2026-10-12T21:00:12",
        }],
        session_id=SESSION_ID, patient_id="patient-1", device_id="device-1",
        documentreference_id="document-1", deviceusestatement_id="session-1",
    )

    observation = observations[0]
    assert observation["status"] == "preliminary"
    assert observation["code"]["coding"][0]["code"] == "999"
    assert "non interprété" in observation["code"]["coding"][0]["display"]
    assert observation["valueQuantity"]["value"] == 5
    assert any(ext.get("valueString") == "2026-10-12T21:00:12" for ext in observation["extension"])


def test_provenance_versions_are_stable_for_same_session_and_mapping_version() -> None:
    args = {
        "session_id": SESSION_ID, "documentreference_id": "document-1",
        "targets": ["DocumentReference/document-1"], "worker_version": "1.0",
        "decoder_version": "0.3", "schema_version": "2", "mapping_version": "m1",
    }

    first = build_provenance(**args)
    second = build_provenance(**args)
    changed_mapping = build_provenance(**{**args, "mapping_version": "m2"})

    assert "id" not in first
    assert "id" not in second
    assert first["extension"] == second["extension"]
    assert first["extension"] != changed_mapping["extension"]
    assert first["target"] == [{"reference": "DocumentReference/document-1"}]


def test_terminology_contains_measurement_event_and_document_codes() -> None:
    systems = build_code_systems("m1")

    assert len(systems) == 3
    observation_codes = {item["code"] for item in systems[0]["concept"]}
    event_codes = {item["code"] for item in systems[1]["concept"]}
    document_codes = {item["code"] for item in systems[2]["concept"]}
    assert all(len(system["identifier"]) == 1 for system in systems)
    assert all(system["identifier"][0]["value"].endswith("#m1") for system in systems)
    assert [system["identifier"][0]["value"] for system in build_code_systems("m2")] != [
        system["identifier"][0]["value"] for system in systems
    ]
    assert "ahi-per-hour" in observation_codes
    assert "airway-pressure-p95" in observation_codes
    assert "101" in event_codes
    assert "wmedf-session-zip" in document_codes
