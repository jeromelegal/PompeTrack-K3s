import logging

from libs.minio_requests import get_object_json, get_object_list, move_object
from metrics.metrics_diary import (
    DIARY_PIPELINE_DURATION_SECONDS,
    DIARY_PIPELINE_LAST_SUCCESS_UNIXTIME,
    DIARY_PIPELINE_OBJECT_FAILURE_TOTAL,
    DIARY_PIPELINE_OBJECT_SUCCESS_TOTAL,
    DIARY_PIPELINE_OBJECT_TOTAL,
    DIARY_PIPELINE_RUN_FAILURE_TOTAL,
    DIARY_PIPELINE_RUN_SUCCESS_TOTAL,
    DIARY_PIPELINE_RUN_TOTAL,
)
from utils.diary import pipeline_diary as process_diary

logger = logging.getLogger("Worker-fhir")
logging.basicConfig(level=logging.INFO)

BUCKET_DIARY = "raw-diary"
BUCKET_PROCESSED = "processed-fhir"


@DIARY_PIPELINE_DURATION_SECONDS.time()
def diary_json_pipeline() -> bool:
    """Import diary pages as DocumentReferences and archive processed exports."""
    DIARY_PIPELINE_RUN_TOTAL.inc()
    objects = get_object_list(bucket=BUCKET_DIARY)
    if not objects:
        logger.info("Aucun objet à traiter dans %s", BUCKET_DIARY)
        DIARY_PIPELINE_RUN_FAILURE_TOTAL.inc()
        return False

    run_success = True
    processed_any = False
    for object_name in objects:
        DIARY_PIPELINE_OBJECT_TOTAL.inc()
        try:
            payload = get_object_json(bucket=BUCKET_DIARY, object_name=object_name)
            if not payload:
                raise ValueError(f"Objet vide ou illisible: {object_name}")
            if not process_diary(payload):
                raise RuntimeError(f"Échec de création des DocumentReference de {object_name}")
            result = move_object(
                object_name=object_name,
                source_bucket=BUCKET_DIARY,
                destination_bucket=BUCKET_PROCESSED,
            )
            if isinstance(result, dict) and not result.get("ok", False):
                raise RuntimeError(f"Échec du déplacement MinIO: {result.get('error')}")
            DIARY_PIPELINE_OBJECT_SUCCESS_TOTAL.inc()
            DIARY_PIPELINE_LAST_SUCCESS_UNIXTIME.set_to_current_time()
            processed_any = True
        except Exception:
            logger.exception("Échec de traitement de l’objet diary %s", object_name)
            DIARY_PIPELINE_OBJECT_FAILURE_TOTAL.inc()
            run_success = False

    if run_success and processed_any:
        DIARY_PIPELINE_RUN_SUCCESS_TOTAL.inc()
        return True
    DIARY_PIPELINE_RUN_FAILURE_TOTAL.inc()
    return False


if __name__ == "__main__":
    logger.info("Pipeline diary: %s", diary_json_pipeline())
