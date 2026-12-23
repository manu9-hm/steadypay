"""Settings, all read from environment variables."""

import os
from pathlib import Path

VERSION = os.getenv("APP_VERSION", "dev")
METRICS_PORT = int(os.getenv("METRICS_PORT", "9000"))
BANK_URL = os.getenv("BANK_URL", "http://localhost:8081")
BANK_TIMEOUT_SECONDS = float(os.getenv("BANK_TIMEOUT_SECONDS", "1.0"))
RECONCILE_INTERVAL_SECONDS = float(os.getenv("RECONCILE_INTERVAL_SECONDS", "5"))
RECONCILE_MIN_AGE_SECONDS = float(os.getenv("RECONCILE_MIN_AGE_SECONDS", "10"))

# Share of payment requests to fail on purpose. Only the bad-release drill sets this.
FAULT_ERROR_RATE = float(os.getenv("FAULT_ERROR_RATE", "0"))


def database_conninfo() -> str:
    """Build the connection string.

    The pool calls this for every new connection, so a rotated password in the mounted
    secret file is picked up without restarting the pod.
    """
    if url := os.getenv("DATABASE_URL"):
        return url
    from psycopg.conninfo import make_conninfo

    password_file = os.getenv("DB_PASSWORD_FILE")
    password = Path(password_file).read_text().strip() if password_file else None
    return make_conninfo(
        host=os.environ["DB_HOST"],
        port=os.getenv("DB_PORT", "5432"),
        dbname=os.getenv("DB_NAME", "steadypay"),
        user=os.getenv("DB_USER", "steadypay"),
        password=password,
        sslmode=os.getenv("DB_SSLMODE", "prefer"),
    )
