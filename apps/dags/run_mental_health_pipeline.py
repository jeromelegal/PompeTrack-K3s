from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from airflow import DAG
from airflow.sdk import task
from airflow.models.xcom_arg import XComArg
from airflow.providers.http.operators.http import HttpOperator

from libs.medplum_header_operator import MedplumHeaderOperator

BUCKET = "raw-mental-health"


def extract_objects(response_text: str) -> list:
    try:
        data = json.loads(response_text)
    except json.JSONDecodeError:
        return []
    if isinstance(data, list):
        return data
    if isinstance(data, dict) and isinstance(data.get("objects"), list):
        return data["objects"]
    return []


with DAG(
    dag_id="mental_health_minio_watch_and_run",
    start_date=datetime(2026, 1, 27, tzinfo=timezone.utc),
    schedule="* */1 * * *",
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 1, "retry_delay": timedelta(minutes=1)},
    tags=["mental-health", "minio", "ingestion"],
) as dag:
    get_ingestion_headers_task = MedplumHeaderOperator(
        task_id="get_ingestion_headers_task",
        scope=["object:list"],
    )
    list_objects = HttpOperator(
        task_id="list_objects",
        http_conn_id="ingestion",
        endpoint=f"/bucket/object-list/{BUCKET}",
        method="GET",
        headers=XComArg(get_ingestion_headers_task),
        log_response=True,
        do_xcom_push=True,
    )

    @task.short_circuit()
    def has_files(response_text: str) -> bool:
        return bool(extract_objects(response_text))

    get_worker_headers_task = MedplumHeaderOperator(
        task_id="get_worker_headers_task",
        scope=["airflow:mental-health"],
    )
    run_worker = HttpOperator(
        task_id="run_worker_mental_health",
        http_conn_id="worker_fhir",
        endpoint="/run/mental-health",
        method="GET",
        headers=XComArg(get_worker_headers_task),
        log_response=True,
    )
    get_logs_headers_task = MedplumHeaderOperator(
        task_id="get_logs_headers_task",
        scope=["fhir:logs"],
    )
    run_transfer_logs = HttpOperator(
        task_id="run_transfer_logs",
        http_conn_id="worker_fhir",
        endpoint="/run/logs",
        method="GET",
        headers=XComArg(get_logs_headers_task),
        log_response=True,
    )

    get_ingestion_headers_task >> list_objects >> has_files(list_objects.output) \
        >> get_worker_headers_task >> run_worker >> get_logs_headers_task >> run_transfer_logs
