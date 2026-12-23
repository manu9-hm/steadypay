from prometheus_client import Counter, Gauge, Histogram

REQUESTS = Counter("http_requests_total", "HTTP requests", ["method", "route", "code"])
LATENCY = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency",
    ["method", "route"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 5),
)
PAYMENTS = Counter("payments_total", "Payments that reached a final state", ["status"])
BANK_CALLS = Counter("bank_requests_total", "Calls to the bank", ["outcome"])
CIRCUIT_OPEN = Gauge("bank_circuit_open", "1 while calls to the bank are being skipped")
PENDING = Gauge("payments_pending", "Payments waiting for a final answer from the bank")
OLDEST_PENDING = Gauge("payments_oldest_pending_seconds", "Age of the oldest pending payment")
LEDGER_MISMATCH = Gauge(
    "ledger_mismatched_accounts", "Accounts whose balance disagrees with their ledger entries"
)
UNACCOUNTED = Gauge("ledger_unaccounted_paise", "Money created or lost across the whole book")
