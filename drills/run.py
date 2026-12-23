#!/usr/bin/env python3
"""Break the running system on purpose while payments flow, and measure what clients saw.

    drills/run.py pod-kill | rolling-update | database-outage | bank-outage | bad-release | all

Every drill ends with the same check: each payment a client got an answer for exists exactly
once in the database, and the books balance. Needs kubectl, helm and a cluster with the
local values file; drills refuse to run against a context that is not a local one.
"""

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from load import Load, summarize  # noqa: E402

LOCAL_CONTEXTS = ("kind-", "k3d-", "minikube", "default", "docker-desktop")


def sh(*command: str, check: bool = True, **kwargs) -> str:
    done = subprocess.run(command, capture_output=True, text=True, **kwargs)
    if check and done.returncode:
        raise SystemExit(f"{' '.join(command)} failed:\n{done.stdout}{done.stderr}")
    return done.stdout.strip()


class Drill:
    def __init__(self, args):
        self.args = args
        self.kubectl = ("kubectl", "-n", args.namespace)

    def pods(self, component: str) -> list[str]:
        selector = f"app.kubernetes.io/component={component}"
        out = sh(
            *self.kubectl,
            "get",
            "pods",
            "-l",
            selector,
            "-o",
            "name",
            "--field-selector=status.phase=Running",
        )
        return out.split()

    def in_reconciler(self, *command: str, check: bool = True) -> str:
        return sh(*self.kubectl, "exec", "deploy/steadypay-reconciler", "--", *command, check=check)

    def bank(self, **faults) -> None:
        code = (
            "import httpx, json, os, sys;"
            "httpx.put(os.environ['BANK_URL'] + '/faults',"
            "json=json.loads(sys.argv[1])).raise_for_status()"
        )
        self.in_reconciler("python", "-c", code, json.dumps(faults))

    def audit(self) -> dict:
        return json.loads(self.in_reconciler("python", "-m", "steadypay.audit", check=False))

    # Each drill returns extra facts to report; the load is already running when it starts.

    def pod_kill(self, load: Load) -> dict:
        """One of three API pods is killed with no graceful shutdown"""
        victim = self.pods("api")[0]
        sh(*self.kubectl, "delete", victim, "--grace-period=0", "--force")
        sh(*self.kubectl, "rollout", "status", "deploy/steadypay-api", "--timeout=120s")
        time.sleep(5)
        return {}

    def rolling_update(self, load: Load) -> dict:
        """Every API pod is replaced, one at a time, as in a normal release"""
        sh(*self.kubectl, "rollout", "restart", "deploy/steadypay-api")
        sh(*self.kubectl, "rollout", "status", "deploy/steadypay-api", "--timeout=180s")
        time.sleep(12)  # let the last old pod finish draining
        return {}

    def database_outage(self, load: Load) -> dict:
        """Postgres is gone for 20 seconds, then comes back"""
        before = {p: self.restarts(p) for p in self.pods("api")}
        # Not `delete --force`: that starts a second Postgres on the same files while the
        # first is still writing, and loses payments. See docs/drills/force-delete.md.
        sh(*self.kubectl, "scale", "statefulset/postgres", "--replicas=0")
        sh(*self.kubectl, "wait", "--for=delete", "pod/postgres-0", "--timeout=60s")
        time.sleep(20)
        sh(*self.kubectl, "scale", "statefulset/postgres", "--replicas=1")
        sh(*self.kubectl, "rollout", "status", "statefulset/postgres", "--timeout=120s")
        time.sleep(15)
        after = {p: self.restarts(p) for p in self.pods("api")}
        return {"api_pods_restarted": sum(after.get(p) != n for p, n in before.items())}

    def restarts(self, pod: str) -> str:
        path = "{.status.containerStatuses[0].restartCount}"
        return sh(*self.kubectl, "get", pod, "-o", f"jsonpath={path}")

    def bank_outage(self, load: Load) -> dict:
        """The bank hangs for 30 seconds, then recovers"""
        self.bank(latency_ms=30_000)
        time.sleep(30)
        peak = self.audit()["pending"]
        self.bank(latency_ms=20)
        recovered = time.monotonic()
        while self.audit()["pending"] > 5:  # a few are always in flight under load
            if time.monotonic() - recovered > 120:
                break
            time.sleep(1)
        return {
            "peak_pending": peak,
            "seconds_to_clear_backlog": round(time.monotonic() - recovered),
        }

    def bad_release(self, load: Load) -> dict:
        """A release that passes its health checks but fails 30% of payments"""
        tag = self.args.bad_tag
        started = time.monotonic()
        env = {
            "PROMETHEUS_URL": self.args.prometheus,
            "NAMESPACE": self.args.namespace,
            "CANARY_SECONDS": "90",
        }
        done = subprocess.run(
            [
                ROOT / "scripts/deploy.sh",
                tag,
                ROOT / "deploy/values/local.yaml",
                "--set-string",
                "canary.extraEnv.FAULT_ERROR_RATE=0.3",
                *self.args.helm_arg,
            ],
            capture_output=True,
            text=True,
            env={**os.environ, **env},
        )
        took = round(time.monotonic() - started)
        print(done.stdout + done.stderr, file=sys.stderr)
        time.sleep(3)
        return {
            "rolled_back": done.returncode == 1 and "ROLL BACK" in done.stdout,
            "seconds_from_deploy_to_rolled_back": took,
            "reason": next((x for x in done.stdout.splitlines() if x.startswith("ROLL BACK")), ""),
        }

    def run(self, name: str) -> dict:
        action = getattr(self, name.replace("-", "_"))
        self.bank(latency_ms=20)
        load = Load(self.args.url, self.args.rate).start()
        time.sleep(8)
        extra = action(load)
        payments = load.stop()

        # Everything must settle without help before the books are checked.
        deadline = time.monotonic() + 90
        while (books := self.audit())["pending"] and time.monotonic() < deadline:
            time.sleep(1)
        result = {"drill": name, "what": action.__doc__, **summarize(payments), **extra}
        result["books"] = books
        result["lost_or_duplicated"] = self.lost_or_duplicated(payments)
        result["passed"] = (
            result["gave_up"] == 0
            and result["lost_or_duplicated"] == 0
            and not any(books[k] for k in ("mismatched_accounts", "unaccounted_paise", "pending"))
            and extra.get("rolled_back", True)
        )
        return result

    def lost_or_duplicated(self, payments) -> int:
        """Compare what clients were told with what the database holds."""
        told = {p.key: p.payment_id for p in payments if p.payment_id}
        code = (
            "import json, sys; from steadypay import config; import psycopg;"
            "keys = json.load(sys.stdin);"
            "conn = psycopg.connect(config.database_conninfo());"
            "rows = conn.execute('SELECT idempotency_key, id::text FROM payments "
            "WHERE idempotency_key = ANY(%s)', (keys,)).fetchall();"
            "print(json.dumps(rows))"
        )
        rows = json.loads(
            sh(
                *self.kubectl,
                "exec",
                "-i",
                "deploy/steadypay-reconciler",
                "--",
                "python",
                "-c",
                code,
                input=json.dumps(list(told)),
            )
        )
        stored = dict(rows)
        wrong = sum(stored.get(key) != payment_id for key, payment_id in told.items())
        return wrong + len(rows) - len(stored)


def markdown(results: list[dict]) -> str:
    lines = [
        "| Drill | Payments | Failed requests | Seconds with failures | p99 | Lost or doubled |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for r in results:
        lines.append(
            f"| {r['what']} | {r['payments']:,} | {r['failed_requests']} ({r['failed_percent']}%) "
            f"| {r['seconds_with_failures']} | {r['p99_ms']} ms | {r['lost_or_duplicated']} |"
        )
    return "\n".join(lines)


def main() -> int:
    drills = ["pod-kill", "rolling-update", "database-outage", "bank-outage", "bad-release"]
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("drill", choices=[*drills, "all"])
    parser.add_argument("--url", default="http://localhost:30080")
    parser.add_argument("--prometheus", default="http://localhost:30090")
    parser.add_argument("--namespace", default="steadypay")
    parser.add_argument("--rate", type=float, default=30, help="payments per second")
    parser.add_argument("--bad-tag", default="bad", help="image tag for the bad release")
    parser.add_argument("--helm-arg", action="append", default=[], help="passed to deploy.sh")
    parser.add_argument("--out", type=Path, default=ROOT / "drills/results")
    args = parser.parse_args()

    context = sh("kubectl", "config", "current-context")
    if not context.startswith(LOCAL_CONTEXTS):
        raise SystemExit(f"refusing to break {context!r}: it does not look like a local cluster")
    urllib.request.urlopen(args.url + "/readyz", timeout=5)

    drill, results = Drill(args), []
    for name in drills if args.drill == "all" else [args.drill]:
        print(f"--- {name}", file=sys.stderr)
        results.append(drill.run(name))
        print(json.dumps(results[-1], indent=2))
    if args.drill == "all":
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "latest.json").write_text(json.dumps(results, indent=2) + "\n")
        (args.out / "latest.md").write_text(markdown(results) + "\n")
    return 0 if all(r["passed"] for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
