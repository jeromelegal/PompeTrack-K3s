import json
import logging
from typing import Any

from fhir_custom.bundle import upload_transaction_bundle
from fhir_custom.worker_template import CreatePreFHIR_mental_health

logger = logging.getLogger(__name__)


def process_mental_health_response(payload: dict[str, Any]) -> bool:
    """Create and atomically upload a QuestionnaireResponse and its analysis."""
    if not isinstance(payload, dict):
        logger.error("Le payload mental health doit être un objet JSON.")
        return False

    try:
        resources, _, _ = CreatePreFHIR_mental_health().process(payload)
        entries = []
        for resource in resources:
            resource_type = resource.get("resourceType")
            resource_id = resource.get("id")
            if not resource_type or not resource_id:
                raise ValueError("Une ressource FHIR doit avoir resourceType et id")
            entries.append({
                "resource": resource,
                "request": {"method": "PUT", "url": f"{resource_type}/{resource_id}"},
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
