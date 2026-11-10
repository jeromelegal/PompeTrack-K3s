"""Convert raw diary exports into provider-compatible FHIR resources."""

import base64
import logging
import os
import uuid
from typing import Any
from urllib.parse import quote

from fhir_custom.bundle import upload_transaction_bundle

logger = logging.getLogger(__name__)

JOURNAL_TAG_SYSTEM = "https://phylcero.fr/fhir/CodeSystem/provider-document-tag"
JOURNAL_TAG = "personal-journal"
JOURNAL_CATEGORY_SYSTEM = "https://phylcero.fr/fhir/CodeSystem/document-category"
JOURNAL_CATEGORY = "personal-journal"
JOURNAL_HASH_SYSTEM = "https://phylcero.fr/fhir/identifier/personal-journal-hash"


def _make_document_reference(page: dict[str, Any], patient_id: str) -> dict[str, Any]:
    title = page.get("title")
    text = page.get("text")
    date = page.get("date")
    page_hash = page.get("hash")
    if not isinstance(title, str) or not title.strip():
        raise ValueError("Une page de journal doit avoir un titre non vide")
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Une page de journal doit avoir un texte non vide")
    if not isinstance(date, str) or not date.strip():
        raise ValueError("Une page de journal doit avoir une date")
    if not isinstance(page_hash, str) or not page_hash.strip():
        raise ValueError("Une page de journal doit avoir un hash")

    return {
        "resourceType": "DocumentReference",
        "identifier": [{"system": JOURNAL_HASH_SYSTEM, "value": page_hash}],
        "status": "current",
        "type": {"text": "Journal intime"},
        "category": [{
            "coding": [{
                "system": JOURNAL_CATEGORY_SYSTEM,
                "code": JOURNAL_CATEGORY,
                "display": "Journal intime",
            }],
            "text": "Journal intime",
        }],
        "subject": {"reference": f"Patient/{patient_id}"},
        "date": date,
        "meta": {"tag": [{
            "system": JOURNAL_TAG_SYSTEM,
            "code": JOURNAL_TAG,
            "display": "Page de journal intime",
        }]},
        "content": [{"attachment": {
            "contentType": "text/plain; charset=utf-8",
            "title": title.strip(),
            "data": base64.b64encode(text.encode("utf-8")).decode("ascii"),
        }}],
    }


def pipeline_diary(payload: Any, patient_id: str | None = None) -> bool:
    """Create all journal pages from one raw-diary JSON export."""
    patient_id = patient_id or os.getenv("MEDPLUM_PATIENT_ID")
    if not patient_id:
        logger.error("MEDPLUM_PATIENT_ID est nécessaire pour importer le journal")
        return False
    if not isinstance(payload, dict) or not isinstance(payload.get("pages"), list):
        logger.error("Le fichier raw-diary doit contenir une liste 'pages'")
        return False
    pages = payload["pages"]
    if not pages:
        logger.warning("Le fichier raw-diary ne contient aucune page")
        return False

    try:
        entries = []
        for page in pages:
            if not isinstance(page, dict):
                raise ValueError("Chaque page doit être un objet JSON")
            page_hash = page.get("hash")
            document = _make_document_reference(page, patient_id)
            entries.append({
                "fullUrl": f"urn:uuid:{uuid.uuid4()}",
                "resource": document,
                "request": {
                    "method": "POST",
                    "url": "DocumentReference",
                    "ifNoneExist": (
                        f"identifier={quote(JOURNAL_HASH_SYSTEM + '|' + page_hash, safe='')}"
                    ),
                },
            })
        return upload_transaction_bundle({
            "resourceType": "Bundle",
            "type": "transaction",
            "entry": entries,
        })
    except Exception:
        logger.exception("Échec de conversion du fichier raw-diary")
        return False
