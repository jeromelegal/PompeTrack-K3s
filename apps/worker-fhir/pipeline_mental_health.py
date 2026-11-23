import logging

from libs.minio_requests import get_object_json, get_object_list, move_object
from metrics.metrics_mental_health import (
    MENTAL_HEALTH_PIPELINE_DURATION_SECONDS,
    MENTAL_HEALTH_PIPELINE_LAST_SUCCESS_UNIXTIME,
    MENTAL_HEALTH_PIPELINE_OBJECT_FAILURE_TOTAL,
    MENTAL_HEALTH_PIPELINE_OBJECT_SUCCESS_TOTAL,
    MENTAL_HEALTH_PIPELINE_OBJECT_TOTAL,
    MENTAL_HEALTH_PIPELINE_RUN_FAILURE_TOTAL,
    MENTAL_HEALTH_PIPELINE_RUN_SUCCESS_TOTAL,
    MENTAL_HEALTH_PIPELINE_RUN_TOTAL,
)
from utils.mental_health import pipeline_mental_health

logger = logging.getLogger("Worker-fhir")
logging.basicConfig(level=logging.INFO)

BUCKET_MENTAL_HEALTH = "raw-mental-health"
BUCKET_PROCESSED = "processed-fhir"


@MENTAL_HEALTH_PIPELINE_DURATION_SECONDS.time()
def mental_health_json_pipeline() -> bool:
    """Transform queued mental-health questionnaires and upload them to FHIR."""
    MENTAL_HEALTH_PIPELINE_RUN_TOTAL.inc()
    objects = get_object_list(bucket=BUCKET_MENTAL_HEALTH)
    if not objects:
        logger.info("Aucun objet à traiter dans %s", BUCKET_MENTAL_HEALTH)
        MENTAL_HEALTH_PIPELINE_RUN_FAILURE_TOTAL.inc()
        return False

    run_success = True
    processed_any = False
    for object_name in objects:
        MENTAL_HEALTH_PIPELINE_OBJECT_TOTAL.inc()
        try:
            payload = get_object_json(bucket=BUCKET_MENTAL_HEALTH, object_name=object_name)
            if not payload:
                raise ValueError(f"Objet vide ou illisible: {object_name}")
            if not pipeline_mental_health(payload):
                raise RuntimeError(f"Échec du traitement FHIR de {object_name}")
            move_object(
                object_name=object_name,
                source_bucket=BUCKET_MENTAL_HEALTH,
                destination_bucket=BUCKET_PROCESSED,
            )
            MENTAL_HEALTH_PIPELINE_OBJECT_SUCCESS_TOTAL.inc()
            MENTAL_HEALTH_PIPELINE_LAST_SUCCESS_UNIXTIME.set_to_current_time()
            processed_any = True
        except Exception:
            logger.exception("Échec de traitement de l’objet mental health %s", object_name)
            MENTAL_HEALTH_PIPELINE_OBJECT_FAILURE_TOTAL.inc()
            run_success = False

    if run_success and processed_any:
        MENTAL_HEALTH_PIPELINE_RUN_SUCCESS_TOTAL.inc()
        return True
    MENTAL_HEALTH_PIPELINE_RUN_FAILURE_TOTAL.inc()
    return False


if __name__ == "__main__":
    logger.info("Pipeline mental health: %s", mental_health_json_pipeline())
