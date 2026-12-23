# How my database drill lost 26 payments

The first version of the database drill killed Postgres like this:

```bash
kubectl delete pod postgres-0 --grace-period=0 --force
```

It reported only one failed request, which looked excellent. The check at the end of the drill disagreed: 26 payments that clients had been told were successful were not in the database.

## Cause

The app was not at fault. Container start and stop times from a second run:

| Time (s) | Event |
| ---: | --- |
| 0.00 | Force delete sent |
| 1.02 | **New** Postgres container starts |
| 2.29 | **Old** Postgres container stops |

For 1.3 seconds two Postgres servers ran on the same files. A force delete removes the pod from the Kubernetes API without waiting for the machine to confirm that it has stopped. The StatefulSet sees that `postgres-0` is gone and starts a new one straight away. The old server was still accepting payments that the new one had not seen, and they were lost when it stopped.

Postgres has a lock file to prevent exactly this, but it relies on process ids, and each container has its own set of those.

## What changed

- The drill now scales the StatefulSet to zero, waits until the pod is really gone, keeps the database down for 20 seconds, and starts it again. Failed requests went up, because the outage is now real. Lost payments went to zero.
- Every drill compares what clients were told with what is stored. Counting errors alone would have called the first run a success.
- Staging and production use RDS, where AWS makes sure that only one instance can write.

**Rule:** never use `--force` on a pod that owns a disk, unless you know its node is dead.
