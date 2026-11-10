from prometheus_client import Counter, Gauge, Histogram

DIARY_PIPELINE_RUN_TOTAL = Counter("diary_pipeline_run_total", "Nombre de lancements du pipeline diary")
DIARY_PIPELINE_RUN_SUCCESS_TOTAL = Counter("diary_pipeline_run_success_total", "Nombre de runs diary réussis")
DIARY_PIPELINE_RUN_FAILURE_TOTAL = Counter("diary_pipeline_run_failure_total", "Nombre de runs diary échoués")
DIARY_PIPELINE_OBJECT_TOTAL = Counter("diary_pipeline_object_total", "Nombre d’objets raw-diary traités")
DIARY_PIPELINE_OBJECT_SUCCESS_TOTAL = Counter("diary_pipeline_object_success_total", "Objets raw-diary traités avec succès")
DIARY_PIPELINE_OBJECT_FAILURE_TOTAL = Counter("diary_pipeline_object_failure_total", "Objets raw-diary en échec")
DIARY_PIPELINE_DURATION_SECONDS = Histogram("diary_pipeline_duration_seconds", "Durée du pipeline diary")
DIARY_PIPELINE_LAST_SUCCESS_UNIXTIME = Gauge("diary_pipeline_last_success_unixtime", "Dernier succès du pipeline diary")
