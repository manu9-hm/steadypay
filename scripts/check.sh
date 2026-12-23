#!/usr/bin/env bash
# Checks that need no cluster: scripts, chart, alert rules, and that nothing is undocumented.
# Needs shellcheck, ruff, helm, kubeconform, promtool.
set -euo pipefail
cd "$(dirname "$0")/.."

echo "--- scripts"
git ls-files -z '*.sh' | xargs -0 shellcheck
ruff check .
ruff format --check .
python3 -m pytest -q scripts/tests

echo "--- chart"
for env in local staging prod; do
  args=(--values "deploy/values/$env.yaml" --set-string image.tag=abc1234
    --set canary.enabled=true --set-string canary.tag=def5678
    --set database.host=db.example.com --set database.externalSecret.remoteKey=key)
  helm lint deploy/chart "${args[@]}" >/dev/null
  # The two operators' own kinds have no built-in schema, so those are skipped
  helm template steadypay deploy/chart --namespace steadypay "${args[@]}" |
    kubeconform -strict -summary -kubernetes-version 1.34.0 \
      -skip PodMonitor,PrometheusRule,ExternalSecret
done

echo "--- alerts"
promtool check rules deploy/chart/files/rules.yaml
promtool test rules monitoring/tests/rules_test.yaml
while read -r alert; do
  [[ -s docs/runbooks/$alert.md ]] || { echo "no runbook for $alert"; exit 1; }
  grep -q "alertname: $alert" monitoring/tests/rules_test.yaml || { echo "no test for $alert"; exit 1; }
done < <(sed -n 's/.*- alert: //p' deploy/chart/files/rules.yaml)
echo "every alert has a runbook and a test"
