#!/usr/bin/env bash
set -euo pipefail

source deploy/versions.sh
./deploy/sync-medplum-version.sh

source deploy/versions.sh
./deploy/sync-medplum-version.sh

apply_dir_ordered() {
  local dir="$1"
  if [ -d "$dir" ] && ls -1 "$dir"/*.yaml >/dev/null 2>&1; then
    echo "==> apply (ordered): $dir"
    # Ordre lexical (00-, 01-, 02-...) = déterministe
    while IFS= read -r f; do
      kubectl apply -f "$f"
    done < <(ls -1 "$dir"/*.yaml | sort)
  else
    echo "==> skip (empty): $dir"
  fi
}

apply_file_if_exists() {
  local f="$1"
  if [ -f "$f" ]; then
    echo "==> apply file: $f"
    kubectl apply -f "$f"
  else
    echo "==> skip (missing): $f"
  fi
}

helm_post_renderer_arg() {
  local plugin_name="$1"
  local renderer_path="$2"
  local plugin_dir="$3"
  local helm_major

  helm_major="$(helm version 2>/dev/null | sed -n 's/.*Version:"v\([0-9][0-9]*\).*/\1/p; s/^v\([0-9][0-9]*\).*/\1/p' | head -n1)"

  if [ "${helm_major:-0}" = 3 ]; then
    printf '%s\n' "$renderer_path"
  else
    if ! helm plugin list 2>/dev/null | awk -v name="$plugin_name" '$1 == name { found = 1 } END { exit found ? 0 : 1 }'; then
      echo "==> Helm 4 post-renderer plugin install: $plugin_name" >&2
      helm plugin install "$plugin_dir" >&2
    fi
    printf '%s\n' "$plugin_name"
  fi
}

helm_post_renderer_arg() {
  local plugin_name="$1"
  local renderer_path="$2"
  local plugin_dir="$3"
  local helm_major

  helm_major="$(helm version 2>/dev/null | sed -n 's/.*Version:"v\([0-9][0-9]*\).*/\1/p; s/^v\([0-9][0-9]*\).*/\1/p' | head -n1)"

  if [ "${helm_major:-0}" = 3 ]; then
    printf '%s\n' "$renderer_path"
  else
    if ! helm plugin list 2>/dev/null | awk -v name="$plugin_name" '$1 == name { found = 1 } END { exit found ? 0 : 1 }'; then
      echo "==> Helm 4 post-renderer plugin install: $plugin_name" >&2
      helm plugin install "$plugin_dir" >&2
    fi
    printf '%s\n' "$plugin_name"
  fi
}

# Namespaces create
echo "==> Namespaces (must come first for Istio injection)"
apply_file_if_exists deploy/namespaces/medplum/00-namespace.yaml
apply_file_if_exists deploy/namespaces/pompetrack-core/00-namespace.yaml
apply_file_if_exists deploy/namespaces/airflow/00-namespace.yaml
apply_file_if_exists deploy/namespaces/monitoring/00-namespace.yaml
apply_file_if_exists deploy/namespaces/pg-backups/00-namespace.yaml
apply_file_if_exists deploy/namespaces/llm-agent/00-namespace.yaml
# apply rbac for pg-backups
apply_file_if_exists deploy/charts/pg-backups/00-rbac.yaml

# Safety: ensure namespaces exist even if YAML missing
kubectl get ns medplum >/dev/null 2>&1 || kubectl apply -f deploy/namespaces/medplum/00-namespace.yaml
kubectl get ns pompetrack-core >/dev/null 2>&1 || kubectl apply -f deploy/namespaces/pompetrack-core/00-namespace.yaml
kubectl get ns airflow >/dev/null 2>&1 || kubectl apply -f deploy/namespaces/airflow/00-namespace.yaml
kubectl get ns monitoring >/dev/null 2>&1 || kubectl apply -f deploy/namespaces/monitoring/00-namespace.yaml
kubectl get ns pg-backups >/dev/null 2>&1 || kubectl apply -f deploy/namespaces/pg-backups/00-namespace.yaml
kubectl get ns llm-agent >/dev/null 2>&1 || kubectl apply -f deploy/namespaces/llm-agent/00-namespace.yaml

# Medplum services
echo "== Services medplum =="
kubectl apply -f deploy/namespaces/medplum/services/

# Net Policies
echo "==> Netpol (strict baseline + targeted allows)"
apply_dir_ordered deploy/namespaces/medplum/netpol
apply_dir_ordered deploy/namespaces/pompetrack-core/netpol
apply_dir_ordered deploy/namespaces/airflow/netpol
apply_dir_ordered deploy/namespaces/monitoring/netpol
apply_dir_ordered deploy/namespaces/pg-backups/netpol
apply_dir_ordered deploy/namespaces/llm-agent/netpol

# Wait for Istio
echo "==> Wait for istiod (validation webhook needs ready endpoints)"
kubectl -n istio-system rollout status deploy/istiod --timeout=180s
kubectl -n istio-system wait --for=condition=Available deploy/istiod --timeout=180s
kubectl -n istio-system get endpoints istiod

# Istio policies
echo "==> Istio policies (PeerAuth/Authz)"
apply_dir_ordered deploy/namespaces/medplum/istio
apply_dir_ordered deploy/namespaces/pompetrack-core/istio
apply_dir_ordered deploy/namespaces/airflow/istio
apply_dir_ordered deploy/namespaces/monitoring/istio
apply_dir_ordered deploy/namespaces/pg-backups/istio
apply_dir_ordered deploy/namespaces/llm-agent/istio

# Secrets scripts
echo "==> Medplum secrets"
./deploy/secrets/medplum/init-secrets.sh
./deploy/secrets/registry/init-secrets.sh

# Helm update
echo "==> Helm deps"
helm dependency update deploy/charts/medplum || true
./deploy/patch-medplum-chart.sh

### Helm umbrella Medplum namespace
echo "==> Helm install/upgrade medplum ${MEDPLUM_VERSION} (with post-renderer patches)"
MEDPLUM_POST_RENDERER="$(helm_post_renderer_arg \
  medplum-post-renderer \
  ./deploy/post-renderer/medplum/kustomize.sh \
  ./deploy/post-renderer/medplum)"
echo "==> Helm install/upgrade medplum ${MEDPLUM_VERSION} (with post-renderer patches)"
MEDPLUM_POST_RENDERER="$(helm_post_renderer_arg \
  medplum-post-renderer \
  ./deploy/post-renderer/medplum/kustomize.sh \
  ./deploy/post-renderer/medplum)"
helm upgrade --install medplum deploy/charts/medplum \
  -f deploy/charts/medplum/values.yaml \
  --set global.medplumVersion="${MEDPLUM_VERSION}" \
  --set global.medplumProviderVersion="${MEDPLUM_PROVIDER_VERSION}" \
  --set global.medplumProviderImageTag="${MEDPLUM_PROVIDER_IMAGE_TAG}" \
  --set medplum.deployment.image.tag="${MEDPLUM_VERSION}" \
  -n medplum \
  --post-renderer "$MEDPLUM_POST_RENDERER"
  --post-renderer "$MEDPLUM_POST_RENDERER"

# Ids medplum create
echo "==> Medplum bootstrap (project + worker-fhir client)"
./deploy/secrets/medplum-config/generate-worker-fhir-medplum-client.sh

# Resync secret provider + redeploy
echo "==> Resync secret provider post-bootstrap"
kubectl -n medplum create secret generic provider-medplum-client \
  --from-env-file=deploy/secrets/medplum/provider-medplum-client.env \
  --dry-run=client -o yaml | kubectl apply -f -

echo "==> Rollout restart provider"
kubectl -n medplum rollout restart deployment medplum-provider
kubectl -n medplum rollout status deployment medplum-provider --timeout=120s

# Secrets scripts
echo "==> Pompetrack-core secrets"
./deploy/secrets/pompetrack-core/init-secrets.sh

# ==> Publish IDs as ConfigMap (non-secret) for pompetrack-core
echo "==> Publish Medplum IDs (ConfigMap)"
kubectl -n pompetrack-core create configmap medplum-ids \
  --from-env-file=deploy/outputs/pompetrack-core/medplum-ids.env \
  -o yaml --dry-run=client \
| kubectl apply -f -

# Helm update
echo "==> Helm deps"
helm dependency update deploy/charts/pompetrack-core || true

### Helm umbrella Pompetrack-core namespace
echo "==> Helm install/upgrade pompetrack-core (with post-renderer patches)"
POMPETRACK_CORE_POST_RENDERER="$(helm_post_renderer_arg \
  pompetrack-core-post-renderer \
  ./deploy/post-renderer/pompetrack-core/kustomize.sh \
  ./deploy/post-renderer/pompetrack-core)"
POMPETRACK_CORE_POST_RENDERER="$(helm_post_renderer_arg \
  pompetrack-core-post-renderer \
  ./deploy/post-renderer/pompetrack-core/kustomize.sh \
  ./deploy/post-renderer/pompetrack-core)"
helm upgrade --install pompetrack-core deploy/charts/pompetrack-core \
  -f deploy/charts/pompetrack-core/values-minio.yaml \
  -n pompetrack-core \
  --post-renderer "$POMPETRACK_CORE_POST_RENDERER"
  --post-renderer "$POMPETRACK_CORE_POST_RENDERER"

# Secrets scripts
echo "==> Airflow secrets"
./deploy/secrets/airflow/init-secrets.sh

# Helm update
echo "==> Helm deps"
helm dependency update deploy/charts/airflow || true

## Helm umbrella Airflow namespace
echo "==> Helm install/upgrade airflow"
helm upgrade --install airflow deploy/charts/airflow \
  -f deploy/charts/airflow/values.yaml \
  -n airflow 

# Secrets scripts
echo "==> Monitoring secrets"
./deploy/secrets/monitoring/init-secrets.sh

# Helm update
echo "==> Helm deps"
helm dependency update deploy/charts/monitoring || true

## Helm umbrella monitoring namespace
echo "==> Helm install/upgrade monitoring"
helm upgrade --install monitoring deploy/charts/monitoring \
  -f deploy/charts/monitoring/values.yaml \
  -n monitoring 

# Secrets scripts
echo "==> LLM-  agent secrets"
./deploy/secrets/llm-agent/init-secrets.sh

# ==> Publish IDs as ConfigMap (non-secret) for llm-agent
echo "==> Publish Medplum IDs (ConfigMap)"
kubectl -n llm-agent create configmap medplum-ids \
  --from-env-file=deploy/outputs/pompetrack-core/medplum-ids.env \
  -o yaml --dry-run=client \
| kubectl apply -f -

# Helm update
echo "==> Helm deps"
helm dependency update deploy/charts/llm-agent || true

## Helm umbrella llm-agent namespace
echo "==> Helm install/upgrade llm-agent"
helm upgrade --install llm-agent deploy/charts/llm-agent \
  -f deploy/charts/llm-agent/values.yaml \
  -n llm-agent 

# Ingress policies
echo "==> Ingress (Traefik objects - always reapplied)"
apply_dir_ordered deploy/namespaces/medplum/ingress
apply_dir_ordered deploy/namespaces/pompetrack-core/ingress
apply_dir_ordered deploy/namespaces/airflow/ingress
apply_dir_ordered deploy/namespaces/monitoring/ingress
apply_dir_ordered deploy/namespaces/llm-agent/ingress

# Copy DAGs to Airflow PVC
echo "==> Copy DAGs to Airflow PVC"
kubectl -n airflow wait --for=condition=Available deployment/airflow-dag-processor --timeout=120s
POD=$(kubectl -n airflow get pod -l component=dag-processor -o jsonpath='{.items[0].metadata.name}')
kubectl -n airflow cp apps/dags/. $POD:/opt/airflow/dags/

# PG-BACKUPS
echo "==> Apply pg-backups secrets"
kubectl apply -f deploy/secrets/pg-backups/secret.yaml
echo "==> Apply pg-backups configmap-script"
kubectl apply -f deploy/charts/pg-backups/configmap-script.yaml
echo "==> Apply pg-backups cronjobs"
kubectl apply -f deploy/charts/pg-backups/cronjobs.yaml

# Verify
echo "==> Done"
kubectl get pods -n medplum
kubectl get pods -n pompetrack-core
kubectl get pods -n airflow
kubectl get pods -n monitoring
kubectl get pods -n llm-agent
kubectl -n pg-backups get cronjob
