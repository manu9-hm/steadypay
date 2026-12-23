"""Apply SQL migrations in order. Runs as a Helm hook before every release."""

import logging
import os
from importlib import resources

import psycopg

from . import config, logs

log = logging.getLogger("steadypay.migrate")
LOCK_ID = 727_001


def migrate(conn: psycopg.Connection) -> list[str]:
    applied = []
    with conn.transaction():
        # Two releases starting together must not run the same migration twice.
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK_ID,))
        conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name text PRIMARY KEY)")
        done = {row[0] for row in conn.execute("SELECT name FROM schema_migrations")}
        files = sorted(
            (f for f in resources.files("steadypay.migrations").iterdir() if f.name[-4:] == ".sql"),
            key=lambda f: f.name,
        )
        for file in files:
            if file.name not in done:
                conn.execute(file.read_text())
                conn.execute("INSERT INTO schema_migrations VALUES (%s)", (file.name,))
                applied.append(file.name)
    return applied


def seed_demo(conn: psycopg.Connection, accounts: int = 200) -> None:
    """Invented accounts with 1,00,000 rupees each."""
    with conn.transaction():
        conn.execute(
            """INSERT INTO accounts (id, opening_paise, balance_paise)
               SELECT 'demo-' || lpad(n::text, 4, '0'), 10000000, 10000000
               FROM generate_series(1, %s) n ON CONFLICT DO NOTHING""",
            (accounts,),
        )


if __name__ == "__main__":
    logs.setup()
    with psycopg.connect(config.database_conninfo(), connect_timeout=5) as connection:
        log.info("migrations applied", extra={"files": migrate(connection)})
        if os.getenv("SEED_DEMO") == "true":
            seed_demo(connection)
            log.info("demo accounts ready")
