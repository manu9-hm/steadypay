#!/usr/bin/env bash
# Make one payment, then find its log line in Elasticsearch by payment id
set -euo pipefail

payment=$(curl -sSf http://localhost:30080/v1/payments -H 'Content-Type: application/json' \
  -H "Idempotency-Key: logging-test-$RANDOM$RANDOM" \
  -d '{"payer_id": "demo-0001", "payee_id": "demo-0002", "amount_paise": 100}' |
  python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')
password=$(kubectl -n logging get secret logs-es-elastic-user -o jsonpath='{.data.elastic}' | base64 -d)

for _ in $(seq 30); do
  hits=$(printf 'user = "elastic:%s"\n' "$password" |
    kubectl -n logging exec -i logs-es-default-0 -c elasticsearch -- \
      curl -sS -K - -k "https://localhost:9200/steadypay-*/_search?q=payment_id:%22$payment%22")
  if grep -q '"status":"SUCCESS"' <<<"$hits"; then
    echo "Found payment $payment in Elasticsearch"
    # Account ids are personal data and must have been masked before they left the app
    if grep -q 'demo-0001' <<<"$hits"; then echo "but the payer is not masked"; exit 1; fi
    exit 0
  fi
  sleep 3
done
echo "Payment $payment never arrived. Last answer: $hits"
exit 1
