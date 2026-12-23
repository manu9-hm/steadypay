#!/usr/bin/env python3
"""Watch a canary in Prometheus and decide whether the release may go on.

Exit code 0 means promote and 1 means roll back. Anything the gate cannot measure (no
traffic, Prometheus down) counts as a reason to roll back. Standard library only.
"""

import argparse
import json
import sys
import time
import urllib.parse
import urllib.request

ROUTE = 'route="/v1/payments"'


class Prometheus:
    def __init__(self, url: str):
        self._url = url.rstrip("/")

    def value(self, query: str) -> float:
        params = urllib.parse.urlencode({"query": query})
        with urllib.request.urlopen(f"{self._url}/api/v1/query?{params}", timeout=5) as response:
            result = json.load(response)["data"]["result"]
        value = float(result[0]["value"][1]) if result else 0.0
        return 0.0 if value != value else value  # NaN: no samples yet


def judge(requests: float, errors: float, p95: float, stable_p95: float, args) -> str | None:
    """Return the reason to roll back, or None if the canary looks healthy so far."""
    if requests >= args.min_requests:
        if errors / requests > args.max_error_ratio:
            return f"{errors:.0f} of {requests:.0f} canary requests failed"
        if p95 > args.max_p95 and p95 > 2 * stable_p95:
            return f"canary p95 is {p95 * 1000:.0f} ms, stable is {stable_p95 * 1000:.0f} ms"
    return None


def watch(prometheus: Prometheus, args, clock=time.monotonic, sleep=time.sleep) -> tuple[bool, str]:
    # The canary's pods are new, so their counters started at zero with this release and
    # can be read as they are. rate() would need several scrapes before it said anything.
    canary = f'{ROUTE},track="canary",version="{args.version}",namespace="{args.namespace}"'
    stable = f'{ROUTE},track="stable",namespace="{args.namespace}"'
    p95 = (
        "histogram_quantile(0.95, sum by (le) "
        "(rate(http_request_duration_seconds_bucket{{{0}}}[1m])))"
    )
    deadline = clock() + args.seconds
    requests, problem = 0.0, "never reached Prometheus"
    while True:
        try:
            requests = prometheus.value(f"sum(http_requests_total{{{canary}}})")
            errors = prometheus.value(f'sum(http_requests_total{{{canary},code=~"5.."}})')
            reason = judge(
                requests,
                errors,
                prometheus.value(p95.format(canary)),
                prometheus.value(p95.format(stable)),
                args,
            )
            problem = None
            print(f"canary: {requests:.0f} requests, {errors:.0f} failed", flush=True)
            if reason:
                return False, reason
        except (OSError, ValueError, KeyError) as exc:
            problem = f"cannot read Prometheus: {exc}"
            print(problem, flush=True)
        if clock() >= deadline:
            break
        sleep(args.every)
    if problem:
        return False, problem
    if requests < args.min_requests:
        return False, f"only {requests:.0f} requests reached the canary, too few to judge"
    return True, f"{requests:.0f} canary requests looked healthy"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--prometheus", required=True)
    parser.add_argument("--version", required=True, help="version label of the canary pods")
    parser.add_argument("--namespace", default="steadypay")
    parser.add_argument("--seconds", type=float, default=120)
    parser.add_argument("--every", type=float, default=5)
    parser.add_argument("--min-requests", type=float, default=50)
    parser.add_argument("--max-error-ratio", type=float, default=0.01)
    parser.add_argument("--max-p95", type=float, default=0.3, help="seconds")
    args = parser.parse_args()
    healthy, reason = watch(Prometheus(args.prometheus), args)
    print(("PROMOTE: " if healthy else "ROLL BACK: ") + reason)
    return 0 if healthy else 1


if __name__ == "__main__":
    sys.exit(main())
