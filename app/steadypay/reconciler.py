"""Finishes payments the bank did not answer in time, and keeps checking the books.

A timeout does not say whether the bank moved the money, so the API never guesses: it
leaves the payment PENDING. This loop repeats the same transfer (the bank dedupes on
payment id) until the bank gives a definite answer.
"""

import logging
import signal
import threading

import psycopg
from prometheus_client import start_http_server
from psycopg_pool import ConnectionPool, PoolTimeout

from . import config, logs, metrics, store
from .bank import Answer, BankClient

log = logging.getLogger("steadypay.reconciler")
BATCH = 200


def reconcile_once(pool: ConnectionPool, bank: BankClient, min_age: float) -> int:
    finished = 0
    for payment in store.pending_payments(pool, min_age, BATCH):
        answer = bank.transfer(payment.id, payment.amount_paise)
        if answer is Answer.UNKNOWN:
            break  # the bank is still unwell; try again next round
        result, changed = store.finish_payment(pool, payment.id, answer is Answer.APPROVED)
        if changed:
            finished += 1
            metrics.PAYMENTS.labels(result.status).inc()
    return finished


def update_gauges(pool: ConnectionPool) -> None:
    count, oldest = store.pending_summary(pool)
    metrics.PENDING.set(count)
    metrics.OLDEST_PENDING.set(oldest)
    books = store.audit(pool)
    metrics.LEDGER_MISMATCH.set(books["mismatched_accounts"])
    metrics.UNACCOUNTED.set(books["unaccounted_paise"])


def main() -> None:
    logs.setup()
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())

    start_http_server(config.METRICS_PORT)
    bank = BankClient()
    with store.open_pool(max_size=2) as pool:
        log.info("started")
        while not stop.is_set():
            finished = 0
            try:
                finished = reconcile_once(pool, bank, config.RECONCILE_MIN_AGE_SECONDS)
                if finished:
                    log.info("finished pending payments", extra={"count": finished})
                update_gauges(pool)
            except (psycopg.OperationalError, PoolTimeout) as exc:
                log.error("database unavailable", extra={"reason": type(exc).__name__})
            # After an outage there is a backlog, so carry on without a pause until it is gone.
            stop.wait(0 if finished == BATCH else config.RECONCILE_INTERVAL_SECONDS)
    log.info("stopped cleanly")


if __name__ == "__main__":
    main()
