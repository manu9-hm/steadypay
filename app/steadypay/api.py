"""HTTP API."""

import logging
import random
import time
from contextlib import asynccontextmanager
from typing import Annotated
from uuid import UUID, uuid4

import psycopg
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from prometheus_client import start_http_server
from psycopg_pool import PoolTimeout
from pydantic import BaseModel, Field

from . import config, logs, metrics, store
from .bank import Answer, BankClient

log = logging.getLogger("steadypay.api")
STATUS_CODES = {"SUCCESS": 201, "PENDING": 202, "FAILED": 402}


@asynccontextmanager
async def lifespan(app: FastAPI):
    logs.setup()
    app.state.pool = store.open_pool()
    app.state.bank = BankClient()
    # Do not wait for the database, and do not exit without it. Kubernetes restarts a failing
    # pod more and more slowly, so the API would stay down for minutes after a short outage.
    app.state.pool.open(wait=False)
    app.state.reached_database = False
    server, thread = start_http_server(config.METRICS_PORT)
    log.info("started")
    yield
    server.shutdown()
    thread.join()
    app.state.pool.close()
    log.info("stopped cleanly")


app = FastAPI(title="SteadyPay", version=config.VERSION, lifespan=lifespan)


@app.middleware("http")
async def observe(request: Request, call_next):
    request_id = request.headers.get("x-request-id") or str(uuid4())
    started = time.perf_counter()
    code = 500
    try:
        response = await call_next(request)
        code = response.status_code
        response.headers["x-request-id"] = request_id
        return response
    finally:
        seconds = time.perf_counter() - started
        # The route template, not the raw path: a label per payment id would swamp Prometheus.
        route = getattr(request.scope.get("route"), "path", "unmatched")
        if route not in ("/healthz", "/readyz"):
            metrics.REQUESTS.labels(request.method, route, str(code)).inc()
            metrics.LATENCY.labels(request.method, route).observe(seconds)
            log.info(
                "request",
                extra={
                    "request_id": request_id,
                    "method": request.method,
                    "route": route,
                    "code": code,
                    "ms": round(seconds * 1000, 1),
                },
            )


@app.exception_handler(PoolTimeout)
@app.exception_handler(psycopg.OperationalError)
async def database_unavailable(request: Request, exc: Exception) -> JSONResponse:
    log.error("database unavailable", extra={"reason": type(exc).__name__})
    return JSONResponse(
        {"detail": "temporarily unavailable, retry with the same Idempotency-Key"},
        status_code=503,
        headers={"Retry-After": "2"},
    )


class PaymentRequest(BaseModel):
    payer_id: str = Field(min_length=1, max_length=64)
    payee_id: str = Field(min_length=1, max_length=64)
    amount_paise: int = Field(gt=0, le=10_000_000)  # up to 1,00,000 rupees


def _render(payment: store.Payment) -> JSONResponse:
    body = {
        "id": str(payment.id),
        "status": payment.status,
        "amount_paise": payment.amount_paise,
        "failure_reason": payment.failure_reason,
    }
    return JSONResponse(body, status_code=STATUS_CODES[payment.status])


@app.post("/v1/payments")
def create_payment(
    body: PaymentRequest,
    request: Request,
    idempotency_key: Annotated[str, Header(min_length=8, max_length=128)],
) -> JSONResponse:
    if config.FAULT_ERROR_RATE and random.random() < config.FAULT_ERROR_RATE:
        raise HTTPException(500, "fault injected by a drill")
    if body.payer_id == body.payee_id:
        raise HTTPException(422, "payer and payee must be different accounts")

    pool = request.app.state.pool
    try:
        payment, is_new = store.begin_payment(
            pool, idempotency_key, body.payer_id, body.payee_id, body.amount_paise
        )
    except store.UnknownAccount:
        raise HTTPException(404, "unknown account") from None
    except store.KeyReused:
        raise HTTPException(422, "Idempotency-Key already used for another payment") from None

    if is_new and payment.status == "PENDING":
        # No database connection is held while waiting for the bank.
        answer = request.app.state.bank.transfer(payment.id, payment.amount_paise)
        if answer is not Answer.UNKNOWN:
            payment, changed = store.finish_payment(pool, payment.id, answer is Answer.APPROVED)
            if changed:
                metrics.PAYMENTS.labels(payment.status).inc()
    elif is_new:
        metrics.PAYMENTS.labels(payment.status).inc()
    log.info(
        "payment",
        extra={
            "payment_id": payment.id,
            "status": payment.status,
            "payer": logs.mask(payment.payer_id),
            "replayed": not is_new,
        },
    )
    return _render(payment)


@app.get("/v1/payments/{payment_id}")
def read_payment(payment_id: UUID, request: Request) -> JSONResponse:
    payment = store.get_payment(request.app.state.pool, payment_id)
    if payment is None:
        raise HTTPException(404, "no such payment")
    response = _render(payment)
    response.status_code = 200
    return response


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    """Liveness. Says nothing about the database: restarting pods does not fix a database."""
    return {"status": "ok"}


@app.get("/readyz")
def readyz(request: Request) -> dict[str, str]:
    """Readiness. Fails until this pod has reached the database once.

    That keeps traffic away from a release with a wrong password or host. After the first
    success it does not check again. If it did, a ten second failover would pull every pod
    out of the Service at once, and clients would get connection errors in place of a clear
    503 that says to retry.
    """
    state = request.app.state
    if not state.reached_database:
        with state.pool.connection(timeout=1) as conn:
            conn.execute("SELECT 1")
        state.reached_database = True
    return {"status": "ready", "version": config.VERSION}
