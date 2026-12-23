# ReconcilerDown

**What it means:** The reconciler has been gone for five minutes. Payments still work, but the ones the bank did not answer stay pending, and nothing is checking the books.

## What to do

1. `kubectl -n steadypay get pods -l app.kubernetes.io/component=reconciler`
2. `kubectl -n steadypay logs deploy/steadypay-reconciler --previous --tail=50`
3. If it started with a release, roll back: `helm -n steadypay rollback steadypay <last good revision> --wait`

It keeps no state, so restarting it, or briefly running two, is safe.
