# ErrorBudgetBurnFast

**What it means:** At least 1.44% of payments have failed with a 5xx over the last hour, and still are. At this rate a month's error budget is gone in two days.

## What to do

1. **Was there a release in the last hour?** `helm -n steadypay history steadypay`. If so, roll back first and look for the cause afterwards:
   `helm -n steadypay rollback steadypay <last good revision> --wait`
2. **Which responses?** The "Payments per second, by response" panel on the SteadyPay dashboard.
   - `503`: the API cannot reach Postgres. Go to step 3.
   - `500`: a bug. Read the errors: `kubectl -n steadypay logs -l app.kubernetes.io/component=api --tail=200 | grep '"error"'`
3. **Is the database up?** `aws rds describe-events --source-type db-instance --duration 60`. During a Multi-AZ failover the API answers 503 and recovers by itself, usually within two minutes. Do not restart the API pods; it does not help and drops the healthy connections.
4. **Is one pod responsible?** `sum by (pod) (rate(http_requests_total{route="/v1/payments",code=~"5.."}[5m]))`. If so, delete that pod.
