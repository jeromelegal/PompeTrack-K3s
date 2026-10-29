import json
import logging
import uuid
from typing import Any
from urllib.parse import quote

from fhir_custom.bundle import upload_transaction_bundle
from fhir_custom.worker_template import CreatePreFHIR_mental_health

logger = logging.getLogger(__name__)


def _without_null_values(value: Any) -> Any:
    """Remove JSON nulls, which Medplum rejects in FHIR resource properties."""
    if isinstance(value, dict):
        return {
            key: _without_null_values(item)
            for key, item in value.items()
            if item is not None
        }
    if isinstance(value, list):
        return [_without_null_values(item) for item in value if item is not None]
    return value


def process_mental_health_response(payload: dict[str, Any]) -> bool:
    """Create and atomically upload a QuestionnaireResponse and its analysis."""
    if not isinstance(payload, dict):
        logger.error("Le payload mental health doit être un objet JSON.")
        return False

    try:
        resources, _, _ = CreatePreFHIR_mental_health().process(payload)
        entries = []
        qr_full_url = f"urn:uuid:{uuid.uuid4()}"
        for resource in resources:
            resource = _without_null_values(resource)
            resource_type = resource.get("resourceType")
            identifier = resource.get("identifier")
            if isinstance(identifier, list):
                identifier = identifier[0] if identifier else None
            if not resource_type or not isinstance(identifier, dict):
                raise ValueError("Chaque ressource FHIR doit avoir un identifier stable")
            identifier_system = identifier.get("system")
            identifier_value = identifier.get("value")
            if not identifier_value:
                raise ValueError("L’identifier FHIR doit contenir value")

            full_url = qr_full_url if resource_type == "QuestionnaireResponse" else f"urn:uuid:{uuid.uuid4()}"
            resource.pop("id", None)
            if resource_type == "DocumentReference":
                for related in resource.get("context", {}).get("related", []):
                    if related.get("reference", "").startswith("QuestionnaireResponse/"):
                        related["reference"] = qr_full_url

            request = {
                "method": "PUT" if identifier_system else "POST",
                "url": (
                    f"{resource_type}?identifier="
                    f"{quote(f'{identifier_system}|{identifier_value}', safe='')}"
                    if identifier_system else resource_type
                ),
            }
            if not identifier_system:
                # A value-only identifier is valid. Use conditional create to
                # avoid assigning a client-side FHIR resource ID, which Medplum
                # rejects for these QuestionnaireResponses.
                request["ifNoneExist"] = f"identifier={quote(str(identifier_value), safe='')}"

            entries.append({
                "fullUrl": full_url,
                "resource": resource,
                "request": request,
            })
        bundle = {"resourceType": "Bundle", "type": "transaction", "entry": entries}
        logger.info("Upload transactionnel mental health: %s ressources", len(entries))
        return upload_transaction_bundle(bundle)
    except Exception:
        logger.exception("Échec de traitement du questionnaire mental health: %s",
                         json.dumps(payload, ensure_ascii=False, default=str))
        return False


def pipeline_mental_health(payload: Any) -> bool:
    """Process one questionnaire payload or a list of questionnaire payloads."""
    payloads = payload if isinstance(payload, list) else [payload]
    if not payloads:
        logger.warning("Aucun questionnaire mental health à traiter.")
        return False

    results = [process_mental_health_response(item) for item in payloads]
    success = all(results)
    if success:
        logger.info("Traitement des questionnaires mental health terminé avec succès")
    else:
        logger.error("Au moins un questionnaire mental health n’a pas été traité")
    return success
