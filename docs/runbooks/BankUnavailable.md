# BankUnavailable

**What it means:** Several calls to the bank failed in a row, so the circuit breaker is open. Payments are accepted and left PENDING. Customers see "processing", not an error.

## What to do

1. Check that it is the bank and not us: `kubectl -n steadypay get networkpolicy`, then the NAT gateway and DNS.
2. Contact the bank with the time the errors began ("Bank calls per second" on the dashboard).
3. Otherwise wait. The breaker tries one call every five seconds and closes by itself, and the reconciler then clears the backlog. Watch "Pending payments" fall.
4. If it lasts more than a few minutes, [PaymentsStuckPending](PaymentsStuckPending.md) will page. Decide with the product owner whether to stop new payments.
