from __future__ import annotations

from typing import Any

from fhir_custom.documentreference import DOCUMENT_TYPE_SYSTEM
from fhir_custom.observation import (
    CODE_SYSTEM,
    EVENT_CODE_SYSTEM,
    KNOWN_EVENT_DISPLAYS,
    SIGNAL_CODES,
    SIGNAL_STATISTICS,
    STATISTIC_DISPLAYS,
)

CODE_SYSTEM_IDENTIFIER_SYSTEM = "https://medplum.phylcero.fr/identifier/wmedf-code-system"


def _concept(code: str, display: str, definition: str | None = None) -> dict[str, str]:
    result = {"code": code, "display": display}
    if definition:
        result["definition"] = definition
    return result


def build_code_systems(mapping_version: str) -> list[dict[str, Any]]:
    observations = [
        _concept("ahi-per-hour", "IAH calculé par le worker", "Événements inclus dans l'IAH calculé par heure de couverture WMEDF."),
        _concept("ahi-event-count", "Nombre d'événements inclus dans l'IAH calculé"),
        _concept("sel-per-hour", "SEL calculé par le worker", "Événements de fin de fuite appariés par heure de couverture WMEDF."),
        _concept("sel-event-count", "Nombre d'événements SEL appariés"),
        _concept("cycle-count-total", "Nombre total de cycles respiratoires"),
        _concept("cycle-count-controlled", "Cycles contrôlés"),
        _concept("cycle-count-patient-triggered", "Cycles déclenchés par le patient"),
        _concept("cycle-controlled-percentage", "Pourcentage de cycles contrôlés"),
    ]
    for label, signal_code in SIGNAL_CODES.items():
        for statistic in SIGNAL_STATISTICS:
            observations.append(_concept(
                f"{signal_code}-{statistic}",
                f"{label} — {STATISTIC_DISPLAYS[statistic]}",
                "Statistique calculée sur les échantillons physiques valides du signal WMEDF.",
            ))

    events = [
        _concept(code, display, "Correspondance empirique, conservée avec l'identifiant brut du fabricant.")
        for code, display in KNOWN_EVENT_DISPLAYS.items()
    ]
    events.extend([
        _concept(code, f"Code d'événement constructeur {code} (non interprété)")
        for code in ("6", "113", "141")
    ])

    return [
        {
            "resourceType": "CodeSystem",
            "identifier": [{"system": CODE_SYSTEM_IDENTIFIER_SYSTEM, "value": f"{CODE_SYSTEM}#{mapping_version}"}],
            "url": CODE_SYSTEM,
            "version": mapping_version,
            "name": "PomptrackWmedfObservations",
            "title": "Indicateurs des sessions WMEDF de Pomptrack",
            "status": "active",
            "experimental": False,
            "caseSensitive": True,
            "content": "fragment",
            "count": len(observations),
            "concept": observations,
        },
        {
            "resourceType": "CodeSystem",
            "identifier": [{"system": CODE_SYSTEM_IDENTIFIER_SYSTEM, "value": f"{EVENT_CODE_SYSTEM}#{mapping_version}"}],
            "url": EVENT_CODE_SYSTEM,
            "version": mapping_version,
            "name": "PomptrackWmedfEvents",
            "title": "Codes d'événements WMEDF de Pomptrack",
            "status": "active",
            "experimental": False,
            "caseSensitive": True,
            "content": "fragment",
            "count": len(events),
            "concept": events,
        },
        {
            "resourceType": "CodeSystem",
            "identifier": [{"system": CODE_SYSTEM_IDENTIFIER_SYSTEM, "value": f"{DOCUMENT_TYPE_SYSTEM}#{mapping_version}"}],
            "url": DOCUMENT_TYPE_SYSTEM,
            "version": mapping_version,
            "name": "PomptrackWmedfDocuments",
            "title": "Types de documents WMEDF de Pomptrack",
            "status": "active",
            "experimental": False,
            "caseSensitive": True,
            "content": "complete",
            "count": 1,
            "concept": [_concept("wmedf-session-zip", "Archive ZIP d'une session WMEDF")],
        },
    ]
