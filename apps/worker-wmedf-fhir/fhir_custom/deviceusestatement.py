from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

SESSION_ID_SYSTEM = "https://medplum.phylcero.fr/identifier/wmedf-session"
EXTENSION_BASE = "https://medplum.phylcero.fr/StructureDefinition/"


def _fhir_datetime(value: str) -> str:
    """Accept only timestamps that already carry a timezone offset."""
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"Date FHIR avec heure sans fuseau: {value}")
    return parsed.isoformat(timespec="seconds").replace("+00:00", "Z")


def _build_raw_dict(
    patient_id: str,
    device_id: str,
    session_id: str,
    documentreference_id: str,
    period_start: str | None = None,
    period_end: str | None = None,
    recorded_start: str | None = None,
    recorded_end: str | None = None,
    recorded_duration_seconds: float | None = None,
    boundary_source: str | None = None,
) -> dict[str, Any]:
    return {
        "patient_id": patient_id,
        "device_id": device_id,
        "session_id": session_id,
        "documentreference_id": documentreference_id,
        "period_start": period_start,
        "period_end": period_end,
        "recorded_start": recorded_start,
        "recorded_end": recorded_end,
        "recorded_duration_seconds": recorded_duration_seconds,
        "boundary_source": boundary_source,
    }


def _build_deviceusestatement_args(raw: dict[str, Any]) -> dict[str, Any]:
    required = ("patient_id", "device_id", "session_id", "documentreference_id")
    if any(not isinstance(raw.get(key), str) or not raw[key].strip() for key in required):
        raise ValueError("patient_id, device_id, session_id et documentreference_id sont obligatoires")

    result: dict[str, Any] = {
        "resourceType": "DeviceUseStatement",
        "identifier": [{"system": SESSION_ID_SYSTEM, "value": raw["session_id"]}],
        "status": "completed",
        "subject": {"reference": f"Patient/{raw['patient_id']}"},
        "device": {"reference": f"Device/{raw['device_id']}"},
        "derivedFrom": [{"reference": f"DocumentReference/{raw['documentreference_id']}"}],
        "recordedOn": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
    }
    start = raw.get("period_start")
    end = raw.get("period_end")
    if start and end:
        normalized_start = _fhir_datetime(start)
        normalized_end = _fhir_datetime(end)
        if datetime.fromisoformat(normalized_end.replace("Z", "+00:00")) <= datetime.fromisoformat(normalized_start.replace("Z", "+00:00")):
            raise ValueError("La période de thérapie doit avoir une fin postérieure au début")
        result["timingPeriod"] = {"start": normalized_start, "end": normalized_end}

    extensions = []
    for key, name in (("recorded_start", "wmedf-recorded-start"), ("recorded_end", "wmedf-recorded-end")):
        if raw.get(key):
            extensions.append({"url": EXTENSION_BASE + name, "valueString": str(raw[key])})
    if raw.get("recorded_duration_seconds") is not None:
        extensions.append({
            "url": EXTENSION_BASE + "wmedf-recorded-duration-seconds",
            "valueDecimal": float(raw["recorded_duration_seconds"]),
        })
    if raw.get("boundary_source"):
        extensions.append({"url": EXTENSION_BASE + "wmedf-boundary-source", "valueString": str(raw["boundary_source"])})
    if extensions:
        result["extension"] = extensions
    return result


def to_fhir_deviceusestatement(raw: dict[str, Any]) -> dict[str, Any]:
    """Build a FHIR R4 DeviceUseStatement for one WMEDF session."""
    if not isinstance(raw, dict):
        raise TypeError("raw doit être un dict")
    return _build_deviceusestatement_args(raw.copy())
