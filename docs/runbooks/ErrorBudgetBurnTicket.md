# ErrorBudgetBurnTicket

**What it means:** Over the last three days more than 0.1% of payments failed. Nothing is on fire, but the budget will not last the month.

## What to do

1. In Kibana, look at `code >= 500` over three days and group by `version` and `route`.
2. Match the spikes to releases and to `aws rds describe-events`.
3. File the cause as normal work. If less than a quarter of the budget is left, hold risky releases until it recovers.
