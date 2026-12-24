from __future__ import annotations

import math
from typing import Any

CODE_SYSTEM = "https://medplum.phylcero.fr/CodeSystem/wmedf-observations"
EVENT_CODE_SYSTEM = "https://medplum.phylcero.fr/CodeSystem/wmedf-events"
IDENTIFIER_SYSTEM = "https://medplum.phylcero.fr/identifier/wmedf-observation"
EXTENSION_BASE = "https://medplum.phylcero.fr/StructureDefinition/"

# Keep the raw vendor IDs. Only these four displays have been cross-checked in
# the project notes; every other ID remains explicitly uninterpreted.
KNOWN_EVENT_DISPLAYS = {
    "101": "Apnée obstructive (association empirique)",
    "111": "Hypopnée obstructive (association empirique)",
    "112": "Hypopnée centrale (association empirique)",
    "330": "Fin de fuite (association empirique)",
}

SIGNAL_CODES = {
    "Airway Pressure": "airway-pressure",
    "Patient Flow": "patient-flow",
    "Online Volume": "online-volume",
    "Leakage Flow": "leakage-flow",
    "Tidal Volume": "tidal-volume",
    "Minute Volume": "minute-volume",
    "Frequency": "respiratory-frequency",
}
SIGNAL_STATISTICS = ("min", "median", "p95", "max")
STATISTIC_DISPLAYS = {"min": "minimum", "median": "médiane", "p95": "95e percentile", "max": "maximum"}
UCUM_CODES = {
    "cmh2o": "cm[H2O]",
    "cm[H2O]": "cm[H2O]",
    "l/min": "L/min",
    "ml": "mL",
    "bpm": "/min",
    "1/min": "/min",
    "/min": "/min",
    "s": "s",
}


def _finite_number(value: Any) -> float | int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        return None
    if isinstance(value, int):
        return value
    return float(value)


def _identifier(value: str) -> list[dict[str, str]]:
    return [{"system": IDENTIFIER_SYSTEM, "value": value}]


def _extension(name: str, value_key: str, value: Any) -> dict[str, Any]:
    return {"url": EXTENSION_BASE + name, value_key: value}


def _base_observation(
    *,
    identifier_value: str,
    code: str,
    display: str,
    patient_id: str,
    device_id: str,
    documentreference_id: str,
    deviceusestatement_id: str,
    effective_period: dict[str, str] | None,
    status: str = "final",
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "resourceType": "Observation",
        "identifier": _identifier(identifier_value),
        "status": status,
        "code": {"coding": [{"system": CODE_SYSTEM, "code": code, "display": display}]},
        "subject": {"reference": f"Patient/{patient_id}"},
        "device": {"reference": f"Device/{device_id}"},
        "derivedFrom": [{"reference": f"DocumentReference/{documentreference_id}"}],
        "extension": [_extension("wmedf-session", "valueReference", {"reference": f"DeviceUseStatement/{deviceusestatement_id}"})],
    }
    if effective_period:
        result["effectivePeriod"] = effective_period
    return result


def _quantity(value: int | float, unit: str, ucum_code: str | None = None) -> dict[str, Any]:
    quantity: dict[str, Any] = {"value": value, "unit": unit}
    if ucum_code:
        quantity.update({"system": "http://unitsofmeasure.org", "code": ucum_code})
    return quantity


def build_summary_observations(
    *,
    summary_document: dict[str, Any],
    manifest: dict[str, Any],
    patient_id: str,
    device_id: str,
    documentreference_id: str,
    deviceusestatement_id: str,
    effective_period: dict[str, str] | None,
) -> list[dict[str, Any]]:
    """Build session indices and selected signal statistics; no raw samples."""
    session_summary = summary_document.get("summary") or {}
    session_id = str(manifest.get("session_id") or manifest.get("source", {}).get("sha256") or "")
    if not session_id:
        raise ValueError("Le manifeste WMEDF ne fournit pas de session_id")
    observations: list[dict[str, Any]] = []

    event_summary = session_summary.get("event_summary") or {}
    for key, code, display, unit, ucum in (
        ("ahi_per_hour", "ahi-per-hour", "IAH calculé par le worker", "/h", "/h"),
        ("ahi_event_count", "ahi-event-count", "Nombre d'événements inclus dans l'IAH calculé", "événements", "1"),
        ("sel_per_hour", "sel-per-hour", "SEL calculé par le worker", "/h", "/h"),
        ("sel_event_count", "sel-event-count", "Nombre d'événements SEL appariés", "événements", "1"),
    ):
        value = _finite_number(event_summary.get(key))
        if value is None:
            continue
        obs = _base_observation(
            identifier_value=f"{session_id}:{code}", code=code, display=display,
            patient_id=patient_id, device_id=device_id,
            documentreference_id=documentreference_id,
            deviceusestatement_id=deviceusestatement_id,
            effective_period=effective_period,
        )
        obs["valueQuantity"] = _quantity(value, unit, ucum)
        obs["method"] = {"text": "Calcul Pompetrack à partir des événements appariés et de la couverture WMEDF."}
        obs["note"] = [{"text": "Indicateur calculé par le worker; ce résultat n'est pas un diagnostic médical."}]
        if key.endswith("_per_hour"):
            obs["extension"].append(_extension(
                "wmedf-duration-basis", "valueString",
                str(event_summary.get("duration_basis", "recorded_wmedf_coverage")),
            ))
            duration = _finite_number(event_summary.get("duration_seconds"))
            if duration is not None:
                obs["extension"].append(_extension("wmedf-recorded-duration-seconds", "valueDecimal", duration))
        observations.append(obs)

    cycle = session_summary.get("breath_cycle_validation") or {}
    if cycle.get("cycle_count_matches") is True and cycle.get("controlled_cycle_count_matches") is True:
        for key, code, display in (
            ("breath_phase_rising_edges", "cycle-count-total", "Nombre total de cycles respiratoires"),
            ("wmedf_controlled_cycles", "cycle-count-controlled", "Cycles contrôlés"),
            ("phase_triggered_cycles", "cycle-count-patient-triggered", "Cycles déclenchés par le patient"),
        ):
            value = _finite_number(cycle.get(key))
            if value is None:
                continue
            obs = _base_observation(
                identifier_value=f"{session_id}:{code}", code=code, display=display,
                patient_id=patient_id, device_id=device_id,
                documentreference_id=documentreference_id,
                deviceusestatement_id=deviceusestatement_id,
                effective_period=effective_period,
            )
            obs["valueQuantity"] = _quantity(value, "cycles", "1")
            obs["method"] = {"text": "Comptage WMEDF recoupé avec les statistiques du jour et les signaux Breath Phase/Phase Trigger."}
            obs["note"] = [{"text": "Le comptage décrit la session exportée et ne constitue pas un diagnostic."}]
            observations.append(obs)
        percentage = _finite_number(cycle.get("controlled_cycle_percentage"))
        if percentage is not None:
            obs = _base_observation(
                identifier_value=f"{session_id}:cycle-controlled-percentage",
                code="cycle-controlled-percentage",
                display="Pourcentage de cycles contrôlés",
                patient_id=patient_id, device_id=device_id,
                documentreference_id=documentreference_id,
                deviceusestatement_id=deviceusestatement_id,
                effective_period=effective_period,
            )
            obs["valueQuantity"] = _quantity(percentage, "%", "%")
            obs["method"] = {"text": "Cycles contrôlés / cycles totaux; association de la session validée par le décodeur."}
            observations.append(obs)

    signal_summaries = session_summary.get("signals") or {}
    availability = manifest.get("signal_availability") or session_summary.get("signal_availability") or {}
    calibrations = {item.get("label"): item for item in manifest.get("signal_calibration", []) if isinstance(item, dict)}
    for label, signal_code in SIGNAL_CODES.items():
        availability_entry = availability.get(label) or {}
        # Do not publish a signal whose valid-sample status is absent or false.
        if availability_entry.get("status") != "available" or availability_entry.get("has_valid_samples") is not True:
            continue
        stats = signal_summaries.get(label) or {}
        calibration = calibrations.get(label) or {}
        source_unit = str(calibration.get("unit") or "").strip()
        ucum_code = UCUM_CODES.get(source_unit.lower())
        for statistic in SIGNAL_STATISTICS:
            value = _finite_number(stats.get(statistic))
            if value is None:
                continue
            code = f"{signal_code}-{statistic}"
            obs = _base_observation(
                identifier_value=f"{session_id}:{code}",
                code=code,
                display=f"{label} — {STATISTIC_DISPLAYS[statistic]}",
                patient_id=patient_id,
                device_id=device_id,
                documentreference_id=documentreference_id,
                deviceusestatement_id=deviceusestatement_id,
                effective_period=effective_period,
            )
            obs["valueQuantity"] = _quantity(value, source_unit or "unité source", ucum_code)
            obs["method"] = {"text": f"Statistique {STATISTIC_DISPLAYS[statistic]} calculée sur les échantillons physiques valides du signal {label}."}
            obs["extension"].append(_extension("wmedf-signal-valid-sample-count", "valueInteger", int(availability_entry.get("valid_sample_count", 0))))
            recorded_duration = _finite_number(session_summary.get("duration_seconds"))
            if recorded_duration is not None:
                obs["extension"].append(_extension("wmedf-recorded-duration-seconds", "valueDecimal", recorded_duration))
            if label == "Leakage Flow":
                obs["note"] = [{"text": "Résumé du canal source; la correspondance avec les valeurs du rapport constructeur reste à valider."}]
            observations.append(obs)
    return observations


def build_event_observations(
    *,
    events: list[dict[str, Any]],
    session_id: str,
    patient_id: str,
    device_id: str,
    documentreference_id: str,
    deviceusestatement_id: str,
) -> list[dict[str, Any]]:
    observations = []
    for index, event in enumerate(events):
        event_id = str(event.get("event_id", "unknown"))
        pairing = str(event.get("pairing_status", "unknown"))
        identifier_value = f"{session_id}:event:{index}"
        obs = {
            "resourceType": "Observation",
            "identifier": _identifier(identifier_value),
            "status": "final" if pairing == "paired" else "preliminary",
            "code": {"coding": [{
                "system": EVENT_CODE_SYSTEM,
                "code": event_id,
                "display": KNOWN_EVENT_DISPLAYS.get(event_id, f"Code d'événement constructeur {event_id} (non interprété)"),
            }]},
            "subject": {"reference": f"Patient/{patient_id}"},
            "device": {"reference": f"Device/{device_id}"},
            "derivedFrom": [{"reference": f"DocumentReference/{documentreference_id}"}],
            "extension": [
                _extension("wmedf-session", "valueReference", {"reference": f"DeviceUseStatement/{deviceusestatement_id}"}),
                _extension("wmedf-event-pairing-status", "valueString", pairing),
                _extension("wmedf-event-index", "valueInteger", index),
            ],
        }
        start_seconds = _finite_number(event.get("start_seconds"))
        end_seconds = _finite_number(event.get("end_seconds"))
        duration_seconds = _finite_number(event.get("duration_seconds"))
        if start_seconds is not None:
            obs["extension"].append(_extension("wmedf-event-start-seconds", "valueDecimal", start_seconds))
        if end_seconds is not None:
            obs["extension"].append(_extension("wmedf-event-end-seconds", "valueDecimal", end_seconds))
        if duration_seconds is not None:
            obs["valueQuantity"] = _quantity(duration_seconds, "s", "s")
        for key, extension_name in (("start_timestamp", "wmedf-event-start-timestamp"), ("end_timestamp", "wmedf-event-end-timestamp")):
            if event.get(key):
                # Decoder timestamps intentionally have no inferred timezone.
                obs["extension"].append(_extension(extension_name, "valueString", str(event[key])))
        if event.get("strength") not in (None, ""):
            obs["extension"].append(_extension("wmedf-event-strength-source", "valueString", str(event["strength"])))
        obs["note"] = [{"text": "Événement détecté dans le fichier source; le code fabricant n'est pas en soi un diagnostic."}]
        observations.append(obs)
    return observations
