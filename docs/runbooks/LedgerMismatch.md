# LedgerMismatch

**What it means:** Account balances disagree with the ledger, or money has appeared or disappeared. This should be impossible, so treat it as a data incident.

## What to do

1. **Stop taking payments** before the evidence is overwritten:
   `kubectl -n steadypay delete hpa steadypay-api && kubectl -n steadypay scale deploy/steadypay-api deploy/steadypay-reconciler --replicas=0`
2. **Take a snapshot:** `aws rds create-db-snapshot --db-instance-identifier steadypay-prod --db-snapshot-identifier ledger-incident-$(date +%s)`
3. **Find the accounts:**
   ```sql
   SELECT a.id, a.balance_paise - a.opening_paise AS balance_moved, coalesce(sum(l.delta_paise), 0) AS ledger_moved
   FROM accounts a LEFT JOIN ledger_entries l ON l.account_id = a.id
   GROUP BY a.id HAVING a.balance_paise - a.opening_paise <> coalesce(sum(l.delta_paise), 0);
   ```
4. Look for anything that wrote to the database without going through the app: a manual fix, a restore, or [two Postgres servers on one disk](../drills/force-delete.md).
5. Correct balances only with a reviewed script that also writes ledger entries. Never edit `balance_paise` alone.
6. Start again with `scripts/deploy.sh` and the version that was running.
