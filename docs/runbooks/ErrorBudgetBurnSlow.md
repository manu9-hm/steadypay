# ErrorBudgetBurnSlow

**What it means:** At least 0.6% of payments have been failing for hours. Too slow for the fast alert, but it uses up the month's budget in five days.

## What to do

Work through [ErrorBudgetBurnFast](ErrorBudgetBurnFast.md). For a slow burn, look first for something partial: one bad pod, one zone, or one kind of request.

In Kibana, `code >= 500` over the last six hours, split by `version` and by pod, usually shows it.
