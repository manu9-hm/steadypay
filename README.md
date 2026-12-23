# SteadyPay

A small UPI-style payments service, and everything needed to keep it running: AWS infrastructure, a release pipeline, monitoring, logs, and drills that break it on purpose.

[![CI](https://github.com/manu9-hm/steadypay/actions/workflows/ci.yml/badge.svg)](https://github.com/manu9-hm/steadypay/actions/workflows/ci.yml)

**Stack:** AWS (VPC, EKS, RDS, S3, EC2, ECR), Terraform, Kubernetes, Helm, Jenkins, Ansible, Docker, Prometheus, Grafana, Elasticsearch, Fluent Bit, Kibana, Python, Bash, PostgreSQL.

## What happens when things break

Each drill sends 30 payments a second and then breaks something. Clients retry with the same idempotency key, as a real payment app would.

| Drill | Payments | Failed requests | Seconds with failures | p99 | Lost or doubled |
| --- | ---: | ---: | ---: | ---: | ---: |
| One of three API pods is killed with no graceful shutdown | 498 | 0 (0.0%) | 0.0 | 34 ms | 0 |
| Every API pod is replaced, one at a time, as in a normal release | 897 | 0 (0.0%) | 0.0 | 42 ms | 0 |
| Postgres is gone for 20 seconds, then comes back | 1,696 | 1458 (46.23%) | 28.1 | 5003 ms | 0 |
| The bank hangs for 30 seconds, then recovers | 1,968 | 0 (0.0%) | 0.0 | 1008 ms | 0 |
| A release that passes its health checks but fails 30% of payments | 1,054 | 28 (2.59%) | 17.0 | 38 ms | 0 |

*Lost or doubled* compares every payment a client got an answer for with what is in the database, and then checks that all balances match the ledger.

- **Bad release:** the canary failed 20 of its first 72 requests. The release script noticed and rolled back 24 seconds after the deploy began, and the other pods never ran the new version.
- **Bank outage:** no request failed. A circuit breaker stops waiting for the bank and answers "pending". 910 payments were waiting at the end of the outage, and all of them finished 27 seconds after the bank came back.
- **Database outage:** requests fail while there is no database, and nothing hides that. The API answers 503, no pod restarts, and every payment goes through on retry.

These numbers are from one run on a single-node k3s cluster with 2 CPU cores. CI repeats all five drills on a three-node kind cluster for every push and posts its own table in the run summary.

The most useful result was a failure: the first version of the database drill [lost 26 payments](docs/drills/force-delete.md).

## How it fits together

```mermaid
flowchart LR
  dev[Push to main] --> jenkins[Jenkins on EC2]
  jenkins -->|image| ecr[ECR]
  jenkins -->|canary, then all pods| api
  subgraph vpc [VPC, private subnets]
    subgraph eks [EKS]
      lb[Internal load balancer] --> api[Payments API, 3+ pods]
      rec[Reconciler]
      prom[Prometheus, Grafana]
      fb[Fluent Bit] --> es[Elasticsearch, Kibana]
    end
    api --> rds[(RDS Postgres)]
    rec --> rds
  end
  api --> bank[Bank]
  rec --> bank
  prom -->|healthy or not| jenkins
  fb --> s3[(S3, one year)]
```

| Folder | What is in it |
| --- | --- |
| [`app`](app) | Payments API, reconciler and bank simulator (Python, FastAPI) |
| [`deploy`](deploy) | Helm chart, settings per environment, cluster add-ons |
| [`scripts`](scripts) | `deploy.sh` (canary release), `release_gate.py` (promote or roll back), `load.py` |
| [`drills`](drills) | The failure drills and their latest results |
| [`infra/terraform`](infra/terraform) | VPC, EKS, RDS, S3, ECR and the Jenkins machine |
| [`infra/ansible`](infra/ansible) | Turns an empty Ubuntu machine into the Jenkins server |
| [`monitoring`](monitoring), [`logging`](logging) | Prometheus, Alertmanager and Grafana; Elasticsearch, Fluent Bit and Kibana |
| [`docs/runbooks`](docs/runbooks) | One page for each alert: what it means and what to do |

## Try it

You need Docker, [kind](https://kind.sigs.k8s.io), kubectl, Helm, Python 3.12 and about 6 GB of free memory.

```bash
make up          # cluster, Prometheus, Grafana, the app
make load        # send payments for a minute
make drills      # break things, about 7 minutes
make logging     # optional: Elasticsearch, Fluent Bit, Kibana
make down
```

The API is on http://localhost:30080 (docs at `/docs`), Prometheus on `:30090` and Grafana on `:30030`. The Grafana user is `admin`, and this prints the password:

```bash
kubectl -n monitoring get secret monitoring-grafana -o jsonpath='{.data.admin-password}' | base64 -d
```

`scripts/test_app.sh` runs the app's tests, and `make check` tests the chart, the alerts and the scripts.

## Decisions worth explaining

**A timeout is not a failure.** If the bank does not answer, it may still have paid. The API leaves the payment pending and the reconciler asks again, with the same payment id, until the bank gives a definite answer. Money moves only when a payment leaves `PENDING`, and only one database transaction can do that.

**Health checks ignore the database.** If readiness depended on it, a ten second failover would take every pod out of the Service at once. Clients would get refused connections in place of a clear 503 that tells them to retry. A new pod does have to reach the database once before it is ready, so a release with a wrong password never receives traffic. Until then it waits and does not exit, because Kubernetes restarts a failing pod more and more slowly, which would stretch a short outage into minutes.

**Passing health checks does not make a release good.** The drill's bad release passes all of them. So one new pod gets a share of real traffic first, and Prometheus decides. If the gate cannot measure (no traffic, Prometheus down), it rolls back.

**Alerts follow the error budget.** The target is 99.9% of payments without a server error over 30 days. Alerts fire on how fast that budget is being used, over two windows, so a short blip wakes nobody and a slow leak still opens a ticket. The rules have [tests](monitoring/tests/rules_test.yaml), and CI fails if an alert has no test or no runbook.

**No long-lived keys.** Pods get AWS access through EKS Pod Identity. Jenkins has no open port and no SSH, only AWS Systems Manager. RDS makes and rotates its own password, and the app reads the current one for each new connection.

**Logs without personal data.** The app logs JSON and masks account ids before they leave the process.

## Deploying to AWS

This creates resources that cost money every hour (EKS, NAT gateways, RDS, EC2). Run `terraform destroy` when you are done.

```bash
cd infra/terraform/bootstrap && terraform init && terraform apply    # once per account
cd .. && cp envs/staging.backend.example envs/staging.backend        # put the bucket name in
terraform init -backend-config=envs/staging.backend
terraform apply -var-file=envs/staging.tfvars -var 'admin_cidrs=["YOUR.IP/32"]'

aws eks update-kubeconfig --name steadypay-staging
export ON_AWS=1 LOG_BUCKET=$(terraform output -raw log_bucket)
../../deploy/platform/install.sh aws monitoring logging

cd ../ansible && cp example.vars.yml staging.yml                     # fill in from terraform output
ansible-galaxy collection install -r requirements.yml
JENKINS_ADMIN_PASSWORD=... ansible-playbook jenkins.yml --limit staging -e @staging.yml
```

After that, Jenkins releases every commit on `main` to staging. Production is a second copy with `prod` in place of `staging`; there, a person starts the pipeline with an image tag that already ran in staging, and approves it.

## What has been tested, and what has not

| Part | Tested by |
| --- | --- |
| Payments: retries, races, refunds, books | 23 tests against a real Postgres |
| Canary release, rollback, drills, network policy | A real Kubernetes cluster, in CI |
| Logging | CI makes a payment and finds it in Elasticsearch |
| Ansible and Jenkins | CI builds a real Jenkins server, checks that a second run changes nothing, and has Jenkins validate the `Jenkinsfile` |
| Terraform | Applied to a [mock of AWS](infra/terraform/tests), then 15 checks on the result, for staging and production |

**Not tested: a real AWS account.** The mock proves that the resources fit together, not that AWS accepts every setting. The parts of the Jenkins pipeline that talk to AWS have not run either.

Known limits:
- The API has no authentication. It expects to sit behind a gateway that has.
- The app connects as the database owner. It should have its own user with fewer rights.
- Jenkins builds on the same machine that holds its settings. A busier team would use separate build agents.
- The ledger check reads the whole ledger every few seconds. With millions of payments it would have to work from daily totals.
- Elasticsearch is a single node.

## License

[MIT](LICENSE). Built by [Hari Jyothi Manohar](https://github.com/manu9-hm). All accounts and payments are invented.
