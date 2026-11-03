#!/usr/bin/env bash
set -euo pipefail

NAMESPACE=medplum
SECRETS_DIR=deploy/secrets/"$NAMESPACE"

for file in "$SECRETS_DIR"/*.env; do
  name="$(basename "$file" .env)"

  kubectl -n "$NAMESPACE" create secret generic "$name" \
    --from-env-file="$file" \
    --dry-run=client -o yaml \
  | kubectl apply -f -
done

# The Provider proxies the mental-health Ollama request server-side so that
# the browser never receives the agent-backend API key.
BACKEND_API_KEY_FILE=deploy/secrets/llm-agent/backend-api-key.env
if [[ -f "$BACKEND_API_KEY_FILE" ]]; then
  kubectl -n "$NAMESPACE" create secret generic provider-agent-backend \
    --from-env-file="$BACKEND_API_KEY_FILE" \
    --dry-run=client -o yaml \
  | kubectl apply -f -
fi
