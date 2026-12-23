"""Client for the bank, with a short timeout and a circuit breaker."""

import threading
import time
from enum import Enum
from uuid import UUID

import httpx

from . import config, metrics


class Answer(Enum):
    APPROVED = "approved"
    DECLINED = "declined"
    UNKNOWN = "unknown"  # timeout, error or open circuit: the bank may or may not have paid


class CircuitBreaker:
    """Stop calling the bank after several failures in a row, then try one call at a time.

    Without this, every request during a bank outage waits for the full timeout and the
    API runs out of threads.
    """

    def __init__(self, max_failures: int = 5, retry_after: float = 5, clock=time.monotonic):
        self._max_failures = max_failures
        self._retry_after = retry_after
        self._clock = clock
        self._lock = threading.Lock()
        self._failures = 0
        self._next_try = 0.0

    def allow(self) -> bool:
        with self._lock:
            if self._failures < self._max_failures:
                return True
            if self._clock() >= self._next_try:
                self._next_try = self._clock() + self._retry_after
                return True
            return False

    def record(self, ok: bool) -> None:
        with self._lock:
            self._failures = 0 if ok else self._failures + 1
            if self._failures >= self._max_failures:
                self._next_try = self._clock() + self._retry_after
            metrics.CIRCUIT_OPEN.set(self._failures >= self._max_failures)


class BankClient:
    def __init__(self, transport: httpx.BaseTransport | None = None, breaker=None):
        self._http = httpx.Client(
            base_url=config.BANK_URL, timeout=config.BANK_TIMEOUT_SECONDS, transport=transport
        )
        self._breaker = breaker or CircuitBreaker()

    def transfer(self, payment_id: UUID, amount_paise: int) -> Answer:
        """Ask the bank to move the money. Safe to repeat: the bank dedupes on payment_id."""
        if not self._breaker.allow():
            metrics.BANK_CALLS.labels("skipped").inc()
            return Answer.UNKNOWN
        try:
            response = self._http.put(
                f"/transfers/{payment_id}", json={"amount_paise": amount_paise}
            )
            response.raise_for_status()
            answer = Answer(response.json()["result"])
        except (httpx.HTTPError, ValueError, KeyError):
            self._breaker.record(ok=False)
            metrics.BANK_CALLS.labels("error").inc()
            return Answer.UNKNOWN
        self._breaker.record(ok=True)
        metrics.BANK_CALLS.labels(answer.value).inc()
        return answer
