#!/usr/bin/env bash
# Install what every cluster needs around the app. Safe to run again.
#
#   deploy/platform/install.sh monitoring logging            on a local cluster
#   ON_AWS=1 LOG_BUCKET=... deploy/platform/install.sh aws monitoring logging
#
# SLACK_WEBHOOK_URL is optional. Without it alerts show in Alertmanager and go nowhere else.
set -euo pipefail
cd "$(dirname "$0")/../.."
# shellcheck source=deploy/platform/versions.sh
. deploy/platform/versions.sh

namespace() { kubectl create namespace "$1" --dry-run=client -o yaml | kubectl apply -f - >/dev/null; }

secret_once() { # namespace, name, literals...: never replaces a secret that exists
  local ns=$1 name=$2
  shift 2
  kubectl -n "$ns" get secret "$name" >/dev/null 2>&1 ||
    kubectl -n "$ns" create secret generic "$name" "$@"
}

install_aws() {
  helm upgrade --install external-secrets external-secrets --namespace external-secrets \
    --create-namespace --repo https://charts.external-secrets.io \
    --version "$EXTERNAL_SECRETS_CHART" --wait --timeout 5m
  kubectl apply -f deploy/platform/aws.yaml
}

install_monitoring() {
  namespace monitoring
  secret_once monitoring alertmanager-slack \
    --from-literal="url=${SLACK_WEBHOOK_URL:-http://127.0.0.1:9/no-slack-configured}"
  local extra=()
  [[ -n ${ON_AWS:-} ]] || extra=(--values monitoring/values-local.yaml)
  helm upgrade --install monitoring kube-prometheus-stack --namespace monitoring \
    --repo https://prometheus-community.github.io/helm-charts --version "$MONITORING_CHART" \
    --values monitoring/values.yaml "${extra[@]}" \
    --wait --timeout 10m
}

install_logging() {
  namespace logging
  helm upgrade --install eck eck-operator --namespace elastic-system --create-namespace \
    --repo https://helm.elastic.co --version "$ECK_CHART" --wait --timeout 5m
  secret_once logging log-writer --type=kubernetes.io/basic-auth \
    --from-literal=username=log-writer --from-literal=roles=log_writer \
    --from-literal="password=$(openssl rand -hex 24)"
  kubectl apply -f logging/elasticsearch.yaml
  echo "Waiting for Elasticsearch (a few minutes the first time)"
  kubectl -n logging wait elasticsearch/logs --for=jsonpath='{.status.phase}'=Ready --timeout=10m
  logging/retention.sh

  local extra=()
  if [[ -n ${ON_AWS:-} ]]; then
    extra=(--values logging/fluent-bit-aws.yaml
      --set "env[1].name=LOG_BUCKET,env[1].value=${LOG_BUCKET:?}"
      --set "env[2].name=AWS_REGION,env[2].value=${AWS_REGION:-ap-south-1}")
  fi
  helm upgrade --install fluent-bit fluent-bit --namespace logging \
    --repo https://fluent.github.io/helm-charts --version "$FLUENT_BIT_CHART" \
    --values logging/fluent-bit.yaml "${extra[@]}" --wait --timeout 5m
}

for part in "$@"; do "install_$part"; done
