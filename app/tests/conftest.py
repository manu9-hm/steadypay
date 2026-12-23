import os

import psycopg
import pytest

from steadypay import migrate, store

# Tests need a real Postgres: the guarantees under test are row locks and constraints.
os.environ.setdefault("DATABASE_URL", "postgresql://steadypay:steadypay@localhost:5432/steadypay")


@pytest.fixture
def pool():
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
        conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
        migrate.migrate(conn)
        migrate.seed_demo(conn, accounts=5)
    with store.open_pool(max_size=20) as db:
        yield db
        # Whatever a test did, the books must balance afterwards.
        assert store.audit(db) == {"mismatched_accounts": 0, "unaccounted_paise": 0}


@pytest.fixture
def balance(pool):
    def read(account: str) -> int:
        with pool.connection() as conn:
            return conn.execute(
                "SELECT balance_paise FROM accounts WHERE id = %s", (account,)
            ).fetchone()[0]

    return read
