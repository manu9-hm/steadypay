#!/usr/bin/env bash
# Release one version: canary first, then everything, or back to where we were.
#
#   scripts/deploy.sh <image-tag> <values-file> [extra helm arguments...]
#
# Environment: NAMESPACE, RELEASE, PROMETHEUS_URL, CANARY_SECONDS
# LOAD_URL makes the script send its own traffic, for clusters with no real users.
set -euo pipefail

tag=${1:?image tag}
values=${2:?values file}
shift 2

namespace=${NAMESPACE:-steadypay}
release=${RELEASE:-steadypay}
here=$(cd "$(dirname "$0")" && pwd)
chart=$here/../deploy/chart

helm_upgrade() {
  # --atomic puts the previous release back by itself if pods never become ready
  helm upgrade --install "$release" "$chart" --namespace "$namespace" \
    --values "$values" --atomic --timeout 5m "$@" >/dev/null
}

current=$(helm get values "$release" --namespace "$namespace" --output json 2>/dev/null |
  python3 -c 'import json,sys; print(json.load(sys.stdin)["image"]["tag"])' 2>/dev/null || true)

if [[ -z $current ]]; then
  echo "First install of $release: nothing to compare a canary with"
  helm_upgrade "$@" --set-string "image.tag=$tag"
  exit 0
fi

good_revision=$(helm history "$release" --namespace "$namespace" --output json |
  python3 -c 'import json,sys; print([r["revision"] for r in json.load(sys.stdin) if r["status"] == "deployed"][-1])')

echo "Canary: $tag next to $current"
helm_upgrade "$@" --set-string "image.tag=$current" \
  --set canary.enabled=true --set-string "canary.tag=$tag"

if [[ -n ${LOAD_URL:-} ]]; then
  python3 "$here/load.py" "$LOAD_URL" --rate 20 --seconds 3600 >/dev/null &
  load_pid=$!
  trap 'kill "$load_pid" 2>/dev/null || true' EXIT
fi

if python3 "$here/release_gate.py" --prometheus "${PROMETHEUS_URL:?}" --version "$tag" \
  --namespace "$namespace" --seconds "${CANARY_SECONDS:-120}"; then
  echo "Promoting $tag"
  helm_upgrade "$@" --set-string "image.tag=$tag"
else
  echo "Rolling back to revision $good_revision ($current)"
  helm rollback "$release" "$good_revision" --namespace "$namespace" --wait --timeout 5m
  exit 1
fi
