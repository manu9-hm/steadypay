# PaymentsSlow

**What it means:** More than 14.4% of payments take longer than 500 ms.

## What to do

1. **Is it the bank?** Check "Bank calls per second" on the dashboard. A bank that is slow but still answers inside the 1 second timeout does not open the circuit breaker, so it shows up here. Contact the bank; lowering `bank.timeoutSeconds` moves payments to the reconciler sooner.
2. **Is it CPU?** `kubectl -n steadypay get hpa`. If it is at `maxReplicas`, raise `autoscaling.maxReplicas`. If pods are Pending, the node group is at its limit.
3. **Is it the database?** RDS Performance Insights, then look for lock waits. Many payments from one account queue on that account's row.
