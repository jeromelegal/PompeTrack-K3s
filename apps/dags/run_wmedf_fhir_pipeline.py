from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from airflow import DAG
from airflow.models.xcom_arg import XComArg
from airflow.providers.http.operators.http import HttpOperator
from airflow.sdk import task

from libs.medplum_header_operator import MedplumHeaderOperator

BUCKET = "raw-wmedf"


def extract_zip_objects(response_text: str) -> list[str]:
    try:
        data = json.loads(response_text)
    except json.JSONDecodeError:
        return []
    if isinstance(data, dict):
        data = data.get("objects")
    if not isinstance(data, list):
        return []
    names = []
    for item in data:
        if isinstance(item, str):
            name = item
        elif isinstance(item, dict):
            name = item.get("name") or item.get("object_name") or item.get("key")
        else:
            name = None
        if isinstance(name, str) and name.lower().endswith(".zip"):
            names.append(name)
    return names


with DAG(
    dag_id="wmedf_fhir_minio_watch_and_run",
    start_date=datetime(2026, 11, 1, tzinfo=timezone.utc),
    schedule="0 * * * *",
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 1, "retry_delay": timedelta(minutes=2)},
    tags=["wmedf", "minio", "fhir"],
) as dag:
    get_ingestion_headers = MedplumHeaderOperator(
        task_id="get_ingestion_headers",
        scope=["object:list"],
    )
    list_objects = HttpOperator(
        task_id="list_raw_wmedf_objects",
        http_conn_id="ingestion",
        endpoint=f"/bucket/object-list/{BUCKET}",
        method="GET",
        headers=XComArg(get_ingestion_headers),
        log_response=False,
        do_xcom_push=True,
    )

    @task.short_circuit()
    def has_zip_objects(response_text: str) -> bool:
        return bool(extract_zip_objects(response_text))

    get_worker_headers = MedplumHeaderOperator(
        task_id="get_worker_headers",
        scope=["airflow:wmedf"],
    )
    run_worker = HttpOperator(
        task_id="run_wmedf_fhir_pipeline",
        http_conn_id="worker_wmedf_fhir",
        endpoint="/run/wmedf",
        method="GET",
        headers=XComArg(get_worker_headers),
        log_response=False,
    )

    get_ingestion_headers >> list_objects >> has_zip_objects(list_objects.output) \
        >> get_worker_headers >> run_worker
