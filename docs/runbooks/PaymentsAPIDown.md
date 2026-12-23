# PaymentsAPIDown

**What it means:** Prometheus has not reached any API pod for a minute. Customers cannot pay.

## What to do

1. `kubectl -n steadypay get pods -l app.kubernetes.io/component=api`
2. **Pods are running:** Prometheus may be the broken part. Send a request yourself: `kubectl -n steadypay port-forward svc/steadypay-api 8080:80`, then `curl localhost:8080/readyz`.
3. **Pods never become ready:** a new pod waits until it has reached the database once. `kubectl -n steadypay logs -l app.kubernetes.io/component=api --tail=50`, then check the `steadypay-db` secret and `aws rds describe-db-instances`.
4. **CrashLoopBackOff or ImagePullBackOff after a release:** `helm -n steadypay rollback steadypay <last good revision> --wait`
5. **No pods, or Pending:** `kubectl get nodes` and `kubectl -n steadypay get events --sort-by=.lastTimestamp`
