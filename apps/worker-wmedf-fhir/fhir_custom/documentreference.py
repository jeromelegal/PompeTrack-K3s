from __future__ import annotations

from typing import Any

DOCUMENT_TYPE_SYSTEM = "https://medplum.phylcero.fr/CodeSystem/documents"
ZIP_HASH_SYSTEM = "https://medplum.phylcero.fr/identifier/sha256-zip"
DECODED_ZIP_HASH_EXTENSION = "https://medplum.phylcero.fr/StructureDefinition/wmedf-decoded-zip-sha256"


def to_fhir_documentreference(raw: dict[str, Any]) -> dict[str, Any]:
    """Build a R4 DocumentReference for the source ZIP kept in object storage."""
    patient_id = raw.get("patient_id")
    zip_sha256 = raw.get("zip_sha256")
    zip_name = raw.get("zip_name")
    object_url = raw.get("object_url")
    if not all(isinstance(value, str) and value.strip() for value in (patient_id, zip_sha256, zip_name, object_url)):
        raise ValueError("patient_id, zip_sha256, zip_name et object_url sont obligatoires")

    attachment: dict[str, Any] = {
        "contentType": "application/zip",
        "title": zip_name,
        "url": object_url,
    }
    if raw.get("zip_size_bytes") is not None:
        attachment["size"] = int(raw["zip_size_bytes"])

    content = [{"attachment": attachment}]
    extensions = []
    decoded = raw.get("decoded_archive")
    if decoded is not None:
        required = ("name", "object_url", "sha256")
        if not isinstance(decoded, dict) or any(
            not isinstance(decoded.get(key), str) or not decoded[key].strip() for key in required
        ):
            raise ValueError("decoded_archive doit fournir name, object_url et sha256")
        decoded_attachment: dict[str, Any] = {
            "contentType": "application/zip",
            "title": f"{decoded['name']} (export décodé avec signaux Parquet)",
            "url": decoded["object_url"],
        }
        if decoded.get("size_bytes") is not None:
            decoded_attachment["size"] = int(decoded["size_bytes"])
        content.append({"attachment": decoded_attachment})
        extensions.append({
            "url": DECODED_ZIP_HASH_EXTENSION,
            "valueString": decoded["sha256"],
        })

    resource = {
        "resourceType": "DocumentReference",
        "identifier": [{"system": ZIP_HASH_SYSTEM, "value": zip_sha256}],
        "status": "current",
        "type": {
            "coding": [{
                "system": DOCUMENT_TYPE_SYSTEM,
                "code": "wmedf-session-zip",
                "display": "Archive ZIP d'une session WMEDF",
            }]
        },
        "subject": {"reference": f"Patient/{patient_id}"},
        "content": content,
    }
    if extensions:
        resource["extension"] = extensions
    return resource
