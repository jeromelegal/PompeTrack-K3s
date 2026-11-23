from prometheus_client import Counter, Gauge, Histogram

MENTAL_HEALTH_PIPELINE_RUN_TOTAL = Counter(
    "mental_health_pipeline_run_total",
    "Nombre de lancements du pipeline mental health",
)
MENTAL_HEALTH_PIPELINE_RUN_SUCCESS_TOTAL = Counter(
    "mental_health_pipeline_run_success_total",
    "Nombre de runs réussis du pipeline mental health",
)
MENTAL_HEALTH_PIPELINE_RUN_FAILURE_TOTAL = Counter(
    "mental_health_pipeline_run_failure_total",
    "Nombre de runs échoués du pipeline mental health",
)
MENTAL_HEALTH_PIPELINE_OBJECT_TOTAL = Counter(
    "mental_health_pipeline_object_total",
    "Nombre d’objets MinIO traités par le pipeline mental health",
)
MENTAL_HEALTH_PIPELINE_OBJECT_SUCCESS_TOTAL = Counter(
    "mental_health_pipeline_object_success_total",
    "Nombre d’objets MinIO traités avec succès",
)
MENTAL_HEALTH_PIPELINE_OBJECT_FAILURE_TOTAL = Counter(
    "mental_health_pipeline_object_failure_total",
    "Nombre d’objets MinIO en échec",
)
MENTAL_HEALTH_PIPELINE_DURATION_SECONDS = Histogram(
    "mental_health_pipeline_duration_seconds",
    "Temps d’exécution du pipeline mental health complet",
)
MENTAL_HEALTH_PIPELINE_LAST_SUCCESS_UNIXTIME = Gauge(
    "mental_health_pipeline_last_success_unixtime",
    "Timestamp Unix du dernier succès du pipeline mental health",
)
