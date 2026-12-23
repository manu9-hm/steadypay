# `make up` gives you the whole system on a laptop with Docker, kind, kubectl and helm.
SHELL := /bin/bash
TAG ?= $(shell git rev-parse --short HEAD)
KIND ?= kind
export PROMETHEUS_URL ?= http://localhost:30090

.PHONY: help up cluster image monitoring logging app load drills test check down

help: ## Show this list
	@grep -E '^[a-z]+:.*##' $(MAKEFILE_LIST) | sed -E 's/:.*## /\t/' | expand -t 14

up: cluster monitoring image app ## Cluster, monitoring and app

cluster:
	$(KIND) get clusters | grep -qx steadypay || $(KIND) create cluster --name steadypay --config deploy/dev/kind.yaml --wait 120s
	kubectl create namespace steadypay --dry-run=client -o yaml | kubectl apply -f -
	kubectl -n steadypay apply -f deploy/dev/postgres.yaml
	kubectl -n steadypay rollout status statefulset/postgres --timeout=180s

image: ## Build the app image and load it into the cluster
	docker build -t steadypay:$(TAG) app
	docker tag steadypay:$(TAG) steadypay:bad
	$(KIND) load docker-image steadypay:$(TAG) steadypay:bad --name steadypay

monitoring: ## Prometheus on :30090, Grafana on :30030
	deploy/platform/install.sh monitoring

logging: ## Elasticsearch, Fluent Bit and Kibana (needs about 4 GB of memory)
	deploy/platform/install.sh logging

app: ## Deploy the current commit, through a canary if something is already running
	LOAD_URL=http://localhost:30080 CANARY_SECONDS=60 scripts/deploy.sh $(TAG) deploy/values/local.yaml --set monitoring.enabled=true

load: ## Send 20 payments a second for a minute
	python3 scripts/load.py http://localhost:30080 --seconds 60

drills: ## Break things on purpose and measure the damage
	python3 drills/run.py all --helm-arg=--set --helm-arg=monitoring.enabled=true

test: ## App tests (needs Postgres, see README)
	cd app && python3 -m pytest -q

check: ## Everything that needs no cluster
	scripts/check.sh

down: ## Delete the cluster
	$(KIND) delete cluster --name steadypay
