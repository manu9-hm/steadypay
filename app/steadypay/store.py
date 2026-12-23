"""Everything that touches money. Each function is one database transaction."""

from dataclasses import dataclass
from uuid import UUID

import psycopg
from psycopg.rows import class_row
from psycopg_pool import ConnectionPool

from . import config


@dataclass
class Payment:
    id: UUID
    idempotency_key: str
    payer_id: str
    payee_id: str
    amount_paise: int
    status: str
    failure_reason: str | None


class UnknownAccount(Exception):
    pass


class KeyReused(Exception):
    """The same idempotency key arrived with different payment details."""


_COLUMNS = "id, idempotency_key, payer_id, payee_id, amount_paise, status, failure_reason"


def open_pool(max_size: int = 10) -> ConnectionPool:
    return ConnectionPool(
        config.database_conninfo,  # a function: called again for each new connection
        min_size=2,
        max_size=max_size,
        timeout=2,
        # Throw away connections that died in a database failover instead of handing them out.
        check=ConnectionPool.check_connection,
        reconnect_timeout=30,
        kwargs={
            "connect_timeout": 3,
            "options": "-c statement_timeout=3000 -c lock_timeout=2000",
        },
        open=False,
    )


def begin_payment(
    pool: ConnectionPool, key: str, payer: str, payee: str, amount: int
) -> tuple[Payment, bool]:
    """Record the payment and take the money from the payer. Returns (payment, is_new).

    If the key was already used, nothing moves and the original payment comes back.
    """
    with pool.connection() as conn, conn.cursor(row_factory=class_row(Payment)) as cur:
        try:
            cur.execute(
                f"""INSERT INTO payments (idempotency_key, payer_id, payee_id, amount_paise)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (idempotency_key) DO NOTHING RETURNING {_COLUMNS}""",
                (key, payer, payee, amount),
            )
        except psycopg.errors.ForeignKeyViolation as exc:
            raise UnknownAccount from exc
        payment = cur.fetchone()
        if payment is None:
            cur.execute(f"SELECT {_COLUMNS} FROM payments WHERE idempotency_key = %s", (key,))
            original = cur.fetchone()
            if (original.payer_id, original.payee_id, original.amount_paise) != (
                payer,
                payee,
                amount,
            ):
                raise KeyReused
            return original, False

        cur.execute(
            """UPDATE accounts SET balance_paise = balance_paise - %(amount)s
               WHERE id = %(payer)s AND balance_paise >= %(amount)s""",
            {"amount": amount, "payer": payer},
        )
        if cur.rowcount == 0:
            cur.execute(
                f"""UPDATE payments SET status = 'FAILED', failure_reason = 'insufficient_funds',
                    completed_at = now() WHERE id = %s RETURNING {_COLUMNS}""",
                (payment.id,),
            )
            return cur.fetchone(), True
        _add_entry(cur, payment.id, payer, "DEBIT", -amount)
        return payment, True


def finish_payment(pool: ConnectionPool, payment_id: UUID, approved: bool) -> tuple[Payment, bool]:
    """Apply the bank's final answer. Returns (payment, changed).

    The API and the reconciler can both get here for one payment. Only the first caller
    finds it PENDING, so the money moves once.
    """
    with pool.connection() as conn, conn.cursor(row_factory=class_row(Payment)) as cur:
        cur.execute(
            f"""UPDATE payments SET status = %s, failure_reason = %s, completed_at = now()
                WHERE id = %s AND status = 'PENDING' RETURNING {_COLUMNS}""",
            (
                "SUCCESS" if approved else "FAILED",
                None if approved else "declined_by_bank",
                payment_id,
            ),
        )
        payment = cur.fetchone()
        if payment is None:
            cur.execute(f"SELECT {_COLUMNS} FROM payments WHERE id = %s", (payment_id,))
            return cur.fetchone(), False
        account = payment.payee_id if approved else payment.payer_id
        cur.execute(
            "UPDATE accounts SET balance_paise = balance_paise + %s WHERE id = %s",
            (payment.amount_paise, account),
        )
        kind = "CREDIT" if approved else "REFUND"
        _add_entry(cur, payment.id, account, kind, payment.amount_paise)
        return payment, True


def _add_entry(cur, payment_id: UUID, account: str, kind: str, delta: int) -> None:
    cur.execute(
        """INSERT INTO ledger_entries (payment_id, account_id, kind, delta_paise)
           VALUES (%s, %s, %s, %s)""",
        (payment_id, account, kind, delta),
    )


def get_payment(pool: ConnectionPool, payment_id: UUID) -> Payment | None:
    with pool.connection() as conn, conn.cursor(row_factory=class_row(Payment)) as cur:
        cur.execute(f"SELECT {_COLUMNS} FROM payments WHERE id = %s", (payment_id,))
        return cur.fetchone()


def pending_payments(pool: ConnectionPool, min_age: float, limit: int = 200) -> list[Payment]:
    with pool.connection() as conn, conn.cursor(row_factory=class_row(Payment)) as cur:
        cur.execute(
            f"""SELECT {_COLUMNS} FROM payments
                WHERE status = 'PENDING' AND created_at < now() - make_interval(secs => %s)
                ORDER BY created_at LIMIT %s""",
            (min_age, limit),
        )
        return cur.fetchall()


def pending_summary(pool: ConnectionPool) -> tuple[int, float]:
    """(how many payments are pending, age of the oldest in seconds)"""
    with pool.connection() as conn:
        count, oldest = conn.execute(
            """SELECT count(*), coalesce(extract(epoch FROM now() - min(created_at)), 0)
               FROM payments WHERE status = 'PENDING'"""
        ).fetchone()
        return count, float(oldest)


def audit(pool: ConnectionPool) -> dict[str, int]:
    """Check the books. Both numbers must be zero at any moment, whatever has just crashed."""
    with pool.connection() as conn, conn.transaction():
        # One snapshot for both queries, or payments landing in between look like lost money.
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        mismatched = conn.execute(
            """SELECT count(*) FROM accounts a
               LEFT JOIN (SELECT account_id, sum(delta_paise) AS moved
                          FROM ledger_entries GROUP BY account_id) l ON l.account_id = a.id
               WHERE a.balance_paise <> a.opening_paise + coalesce(l.moved, 0)"""
        ).fetchone()[0]
        unaccounted = conn.execute(
            """SELECT (SELECT coalesce(sum(balance_paise - opening_paise), 0) FROM accounts)
                    + (SELECT coalesce(sum(amount_paise), 0) FROM payments
                       WHERE status = 'PENDING')"""
        ).fetchone()[0]
    return {"mismatched_accounts": mismatched, "unaccounted_paise": int(unaccounted)}
