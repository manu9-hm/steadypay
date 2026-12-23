| Drill | Payments | Failed requests | Seconds with failures | p99 | Lost or doubled |
| --- | ---: | ---: | ---: | ---: | ---: |
| One of three API pods is killed with no graceful shutdown | 498 | 0 (0.0%) | 0.0 | 34 ms | 0 |
| Every API pod is replaced, one at a time, as in a normal release | 897 | 0 (0.0%) | 0.0 | 42 ms | 0 |
| Postgres is gone for 20 seconds, then comes back | 1,696 | 1458 (46.23%) | 28.1 | 5003 ms | 0 |
| The bank hangs for 30 seconds, then recovers | 1,968 | 0 (0.0%) | 0.0 | 1008 ms | 0 |
| A release that passes its health checks but fails 30% of payments | 1,054 | 28 (2.59%) | 17.0 | 38 ms | 0 |
