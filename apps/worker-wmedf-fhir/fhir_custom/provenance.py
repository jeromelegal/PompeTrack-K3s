from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

EXTENSION_BASE = "https://medplum.phylcero.fr/StructureDefinition/"


def build_provenance(
    *,
    session_id: str,
    documentreference_id: str,
    targets: list[str],
    worker_version: str,
    decoder_version: str,
    schema_version: str,
    mapping_version: str,
    recorded: datetime | None = None,
) -> dict[str, Any]:
    recorded = recorded or datetime.now(timezone.utc)
    recorded_text = recorded.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    return {
        "resourceType": "Provenance",
        "target": [{"reference": target} for target in targets],
        "recorded": recorded_text,
        "activity": {
            "coding": [{"system": "http://terminology.hl7.org/CodeSystem/v3-DataOperation", "code": "CREATE", "display": "create"}],
            "text": "Transformation WMEDF vers FHIR",
        },
        "agent": [{
            "type": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/provenance-participant-type", "code": "assembler", "display": "Assembler"}]},
            "who": {"display": "worker-wmedf-fhir"},
        }],
        "entity": [{"role": "source", "what": {"reference": f"DocumentReference/{documentreference_id}"}}],
        "extension": [
            {"url": EXTENSION_BASE + "wmedf-worker-version", "valueString": worker_version},
            {"url": EXTENSION_BASE + "wmedf-decoder-version", "valueString": decoder_version},
            {"url": EXTENSION_BASE + "wmedf-schema-version", "valueString": schema_version},
            {"url": EXTENSION_BASE + "wmedf-mapping-version", "valueString": mapping_version},
            {"url": EXTENSION_BASE + "wmedf-session-id", "valueString": session_id},
        ],
    }
