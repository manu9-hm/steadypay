#!/usr/bin/env bash
# Tell Elasticsearch to delete payment log indices after 14 days. S3 keeps the long history.
set -euo pipefail

password=$(kubectl -n logging get secret logs-es-elastic-user -o jsonpath='{.data.elastic}' | base64 -d)

put() { # The password goes in on stdin, so it never shows in a process list
  printf 'user = "elastic:%s"\n' "$password" |
    kubectl -n logging exec -i logs-es-default-0 -c elasticsearch -- \
      curl -sS --fail-with-body -K - -k -X PUT "https://localhost:9200/$1" \
      -H 'Content-Type: application/json' -d "$2"
  echo
}

put _ilm/policy/steadypay '{"policy":{"phases":{"delete":{"min_age":"14d","actions":{"delete":{}}}}}}'
put _index_template/steadypay '{
  "index_patterns": ["steadypay-*"],
  "template": {
    "settings": {"index.lifecycle.name": "steadypay", "number_of_replicas": 0},
    "mappings": {"properties": {
      "payment_id": {"type": "keyword"}, "request_id": {"type": "keyword"},
      "status": {"type": "keyword"}, "route": {"type": "keyword"}, "level": {"type": "keyword"},
      "version": {"type": "keyword"}, "code": {"type": "integer"}, "ms": {"type": "float"}
    }}
  }
}'
