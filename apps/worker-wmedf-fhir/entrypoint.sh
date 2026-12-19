#!/bin/sh
set -eu
if [ -n "${TOKEN_AUDIENCE_AIRFLOW_FILE:-}" ] && [ -f "$TOKEN_AUDIENCE_AIRFLOW_FILE" ]; then
  export TOKEN_AUDIENCE_AIRFLOW="$(tr -d '\r\n' < "$TOKEN_AUDIENCE_AIRFLOW_FILE")"
fi
exec "$@"
