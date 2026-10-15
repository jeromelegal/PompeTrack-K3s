#!/usr/bin/env bash
set -euo pipefail

NAMESPACE=llm-agent
SECRETS_DIR=deploy/secrets/"$NAMESPACE"

for file in "$SECRETS_DIR"/*.env; do
  name="$(basename "$file" .env)"

  kubectl -n "$NAMESPACE" create secret generic "$name" \
    --from-env-file="$file" \
    --dry-run=client -o yaml \
  | kubectl apply -f -
done

# The mental-health workload runs in another namespace and needs its own copy
# of the backend API key. Kubernetes Secrets cannot be referenced cross-namespace.
if [[ -f "$SECRETS_DIR/backend-api-key.env" ]] && kubectl get namespace pompetrack-core >/dev/null 2>&1; then
  kubectl -n pompetrack-core create secret generic mental-health-agent-backend \
    --from-env-file="$SECRETS_DIR/backend-api-key.env" \
    --dry-run=client -o yaml \
  | kubectl apply -f -
fi
