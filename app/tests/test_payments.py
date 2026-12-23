from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from steadypay import api, config, migrate, reconciler, store
from steadypay.bank import Answer, BankClient, CircuitBreaker

A, B = "demo-0001", "demo-0002"
START = 10_000_000


class FakeBank:
    def __init__(self, answer=Answer.APPROVED):
        self.answer, self.calls = answer, []

    def transfer(self, payment_id, amount_paise):
        self.calls.append(payment_id)
        return self.answer


@pytest.fixture
def bank():
    return FakeBank()


@pytest.fixture
def client(pool, bank):
    # No `with`: the test supplies its own pool and bank in place of the startup code.
    api.app.state.pool, api.app.state.bank = pool, bank
    return TestClient(api.app)


def pay(client, key=None, amount=500_00, payer=A, payee=B):
    return client.post(
        "/v1/payments",
        json={"payer_id": payer, "payee_id": payee, "amount_paise": amount},
        headers={"Idempotency-Key": key or str(uuid4())},
    )


def test_successful_payment_moves_money(client, balance):
    response = pay(client)
    assert response.status_code == 201
    assert response.json()["status"] == "SUCCESS"
    assert (balance(A), balance(B)) == (START - 500_00, START + 500_00)


def test_same_key_twenty_times_at_once_pays_once(client, bank, balance):
    with ThreadPoolExecutor(20) as threads:
        responses = list(threads.map(lambda _: pay(client, key="same-key-1"), range(20)))
    assert len({r.json()["id"] for r in responses}) == 1
    assert len(bank.calls) == 1
    assert balance(B) == START + 500_00


def test_key_reused_with_different_details_is_refused(client, balance):
    pay(client, key="same-key-2", amount=100)
    assert pay(client, key="same-key-2", amount=999).status_code == 422
    assert balance(B) == START + 100


def test_simultaneous_payments_cannot_overdraw(client, balance):
    # Twenty payments of 10% of the balance: exactly ten can succeed.
    with ThreadPoolExecutor(20) as threads:
        codes = [
            r.status_code for r in threads.map(lambda _: pay(client, amount=START // 10), range(20))
        ]
    assert sorted(codes) == [201] * 10 + [402] * 10
    assert balance(A) == 0


def test_declined_payment_is_refunded(client, bank, balance):
    bank.answer = Answer.DECLINED
    response = pay(client)
    assert response.status_code == 402
    assert response.json()["failure_reason"] == "declined_by_bank"
    assert (balance(A), balance(B)) == (START, START)


@pytest.mark.parametrize("final", [Answer.APPROVED, Answer.DECLINED])
def test_unanswered_payment_waits_then_reconciles(client, pool, bank, balance, final):
    bank.answer = Answer.UNKNOWN
    response = pay(client)
    assert response.status_code == 202
    assert (balance(A), balance(B)) == (START - 500_00, START)  # held, not paid

    assert reconciler.reconcile_once(pool, bank, min_age=0) == 0  # bank still down
    bank.answer = final
    assert reconciler.reconcile_once(pool, bank, min_age=0) == 1
    assert reconciler.reconcile_once(pool, bank, min_age=0) == 0
    expected = (START - 500_00, START + 500_00) if final is Answer.APPROVED else (START, START)
    assert (balance(A), balance(B)) == expected


def test_api_and_reconciler_finishing_together_pay_once(pool, balance):
    payment, _ = store.begin_payment(pool, "race-key-1", A, B, 700)
    with ThreadPoolExecutor(10) as threads:
        results = list(
            threads.map(lambda _: store.finish_payment(pool, payment.id, True), range(10))
        )
    assert [changed for _, changed in results].count(True) == 1
    assert balance(B) == START + 700


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"payee": A}, 422),
        ({"payee": "nobody"}, 404),
        ({"amount": 0}, 422),
        ({"amount": -5}, 422),
    ],
)
def test_bad_requests_are_refused(client, change, code):
    assert pay(client, **change).status_code == code


def test_missing_key_is_refused(client):
    body = {"payer_id": A, "payee_id": B, "amount_paise": 1}
    assert client.post("/v1/payments", json=body).status_code == 422


def test_read_payment(client):
    created = pay(client).json()
    assert client.get(f"/v1/payments/{created['id']}").json() == created
    assert client.get(f"/v1/payments/{uuid4()}").status_code == 404


def test_ready_only_after_reaching_the_database_once(client, pool, monkeypatch):
    api.app.state.reached_database = False
    with monkeypatch.context() as env:
        env.setenv("DATABASE_URL", "postgresql://nobody@127.0.0.1:1/none")
        api.app.state.pool = down = store.open_pool()
        down.open(wait=False)
        assert client.get("/readyz").status_code == 503
        assert client.get("/healthz").status_code == 200  # alive, so Kubernetes leaves it alone

    api.app.state.pool = pool
    assert client.get("/readyz").status_code == 200
    api.app.state.pool = down  # a later outage must not take the pod out of the Service
    assert client.get("/readyz").status_code == 200
    down.close()


def test_audit_notices_missing_money(pool):
    with pool.connection() as conn:
        conn.execute("UPDATE accounts SET balance_paise = balance_paise - 1 WHERE id = %s", (A,))
    assert store.audit(pool) == {"mismatched_accounts": 1, "unaccounted_paise": -1}
    with pool.connection() as conn:
        conn.execute("UPDATE accounts SET balance_paise = balance_paise + 1 WHERE id = %s", (A,))


def test_migrations_run_once(pool):
    with pool.connection() as conn:
        assert migrate.migrate(conn) == []


def test_breaker_opens_then_lets_one_call_through():
    now = [0.0]
    breaker = CircuitBreaker(max_failures=2, retry_after=5, clock=lambda: now[0])
    for _ in range(2):
        assert breaker.allow()
        breaker.record(ok=False)
    assert not breaker.allow()
    now[0] = 5.0
    assert [breaker.allow(), breaker.allow()] == [True, False]
    breaker.record(ok=True)
    assert breaker.allow()


@pytest.mark.parametrize(
    "reply",
    [
        httpx.Response(503),
        httpx.Response(200, text="not json"),
        httpx.Response(200, json={"result": "maybe"}),
        httpx.ReadTimeout("slow"),
    ],
)
def test_unclear_bank_replies_never_count_as_an_answer(reply):
    def handler(request):
        if isinstance(reply, Exception):
            raise reply
        return reply

    client = BankClient(transport=httpx.MockTransport(handler))
    assert client.transfer(uuid4(), 100) is Answer.UNKNOWN


def test_rotated_password_is_read_again(monkeypatch, tmp_path):
    secret = tmp_path / "password"
    monkeypatch.delenv("DATABASE_URL")
    monkeypatch.setenv("DB_HOST", "db")
    monkeypatch.setenv("DB_PASSWORD_FILE", str(secret))
    secret.write_text("old\n")
    assert "password=old" in config.database_conninfo()
    secret.write_text("new\n")
    assert "password=new" in config.database_conninfo()
