# PaymentsStuckPending

**What it means:** A payment has been PENDING for over five minutes. The customer's money is held and has not arrived.

## What to do

1. **Is [BankUnavailable](BankUnavailable.md) firing too?** Then this is the expected result of the outage. The reconciler finishes these payments when the bank is back. Tell support, and do not touch the rows.
2. **Is the reconciler running?** `kubectl -n steadypay logs deploy/steadypay-reconciler --tail=50`. Restarting it is always safe: `kubectl -n steadypay rollout restart deploy/steadypay-reconciler`
3. **Is it one payment only?** The reconciler takes the oldest first and stops at the first unclear answer, so one payment the bank always fails on blocks the rest. Find it with
   `SELECT id, created_at FROM payments WHERE status = 'PENDING' ORDER BY created_at LIMIT 5;`
   and ask the bank about that id.

Never set a payment to FAILED by hand. The bank may already have paid it, and the customer would be refunded as well.
