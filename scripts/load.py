#!/usr/bin/env python3
"""Send a steady stream of payments the way a careful client does, and count what happened.

Each payment gets one Idempotency-Key. If a call fails or returns 5xx, the client repeats it
with the same key until it gets an answer. Every call opens a new connection, which is the
hardest case for a rolling update. Standard library only, so it runs anywhere.
"""

import argparse
import http.client
import json
import random
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from urllib.parse import urlparse


@dataclass
class Payment:
    key: str
    started: float  # seconds since the load began
    attempts: list[tuple[float, str, float]] = field(default_factory=list)  # when, result, seconds
    payment_id: str | None = None
    status: str | None = None


class Load:
    def __init__(self, url: str, rate: float, give_up_after: float = 90, accounts: int = 200):
        parsed = urlparse(url)
        self._host, self._port = parsed.hostname, parsed.port or 80
        self._rate, self._give_up_after, self._accounts = rate, give_up_after, accounts
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self.payments: list[Payment] = []

    def now(self) -> float:
        return time.monotonic() - self._t0

    def start(self) -> "Load":
        self._t0 = time.monotonic()
        self._thread.start()
        return self

    def stop(self) -> list[Payment]:
        self._stop.set()
        self._thread.join()
        return self.payments

    def _run(self) -> None:
        # Payments start on a fixed clock, not when the previous one ends. Otherwise a slow
        # API would be sent less traffic and would look better than it is.
        with ThreadPoolExecutor(200) as threads:
            for n in range(10**9):
                if self._stop.wait(max(0.0, n / self._rate - self.now())):
                    return
                payment = Payment(str(uuid.uuid4()), self.now())
                self.payments.append(payment)
                threads.submit(self._pay, payment)

    def _pay(self, payment: Payment) -> None:
        payer, payee = random.sample(range(1, self._accounts + 1), 2)
        body = json.dumps(
            {
                "payer_id": f"demo-{payer:04}",
                "payee_id": f"demo-{payee:04}",
                "amount_paise": random.randrange(100, 5000, 100),
            }
        )
        delay = 0.1
        while self.now() - payment.started < self._give_up_after:
            began = self.now()
            try:
                conn = http.client.HTTPConnection(self._host, self._port, timeout=5)
                headers = {"Content-Type": "application/json", "Idempotency-Key": payment.key}
                conn.request("POST", "/v1/payments", body, headers)
                response = conn.getresponse()
                result, reply = str(response.status), json.loads(response.read())
            except (OSError, http.client.HTTPException, ValueError) as exc:
                result, reply = type(exc).__name__, {}
            finally:
                conn.close()
            payment.attempts.append((began, result, self.now() - began))
            if result in ("201", "202", "402"):
                payment.payment_id, payment.status = reply["id"], reply["status"]
                return
            time.sleep(delay * random.uniform(0.5, 1.5))
            delay = min(delay * 2, 2)


def summarize(payments: list[Payment]) -> dict:
    attempts = [a for p in payments for a in p.attempts]
    failed = sorted(a for a in attempts if a[1] not in ("201", "202", "402"))
    took = sorted(a[2] for a in attempts) or [0]
    codes: dict[str, int] = {}
    for _, result, _ in attempts:
        codes[result] = codes.get(result, 0) + 1
    return {
        "payments": len(payments),
        "requests": len(attempts),
        "failed_requests": len(failed),
        "failed_percent": round(100 * len(failed) / max(1, len(attempts)), 2),
        "seconds_with_failures": round(failed[-1][0] - failed[0][0], 1) if failed else 0.0,
        "gave_up": sum(p.payment_id is None for p in payments),
        "p50_ms": round(1000 * took[len(took) // 2]),
        "p99_ms": round(1000 * took[int(len(took) * 0.99)]),
        "responses": dict(sorted(codes.items())),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("url")
    parser.add_argument("--rate", type=float, default=20, help="payments per second")
    parser.add_argument("--seconds", type=float, default=30)
    args = parser.parse_args()
    load = Load(args.url, args.rate).start()
    try:
        time.sleep(args.seconds)
    except KeyboardInterrupt:
        pass
    print(json.dumps(summarize(load.stop()), indent=2))
