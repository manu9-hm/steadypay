#!/usr/bin/env bash
# Run the app's tests in a clean environment against a throwaway Postgres in Docker
set -euo pipefail
cd "$(dirname "$0")/../app"

database=$(docker run --rm -d -p 127.0.0.1::5432 -e POSTGRES_USER=steadypay \
  -e POSTGRES_PASSWORD=steadypay postgres:17-alpine)
trap 'docker stop "$database" >/dev/null' EXIT
port=$(docker port "$database" 5432/tcp | cut -d: -f2)
for _ in $(seq 60); do docker exec "$database" pg_isready -qh 127.0.0.1 -U steadypay && break; sleep 0.5; done

python3 -m venv .venv
.venv/bin/pip install --quiet -e '.[dev]'
DATABASE_URL="postgresql://steadypay:steadypay@127.0.0.1:$port/steadypay" \
  .venv/bin/python -m pytest -q --junitxml=results.xml "$@"
