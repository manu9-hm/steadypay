CREATE TABLE accounts (
    id              text PRIMARY KEY,
    opening_paise   bigint NOT NULL CHECK (opening_paise >= 0),
    balance_paise   bigint NOT NULL CHECK (balance_paise >= 0)
);

CREATE TABLE payments (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    idempotency_key text NOT NULL UNIQUE,
    payer_id        text NOT NULL REFERENCES accounts (id),
    payee_id        text NOT NULL REFERENCES accounts (id),
    amount_paise    bigint NOT NULL CHECK (amount_paise > 0),
    status          text NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING', 'SUCCESS', 'FAILED')),
    failure_reason  text,
    created_at      timestamptz NOT NULL DEFAULT now(),
    completed_at    timestamptz,
    CHECK (payer_id <> payee_id)
);

-- The reconciler reads this every few seconds; it stays tiny because payments leave it.
CREATE INDEX payments_pending_idx ON payments (created_at) WHERE status = 'PENDING';

CREATE TABLE ledger_entries (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    payment_id      uuid NOT NULL REFERENCES payments (id),
    account_id      text NOT NULL REFERENCES accounts (id),
    kind            text NOT NULL CHECK (kind IN ('DEBIT', 'CREDIT', 'REFUND')),
    delta_paise     bigint NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now(),
    -- The last line of defence against paying or refunding the same payment twice.
    UNIQUE (payment_id, kind)
);
CREATE INDEX ledger_entries_account_idx ON ledger_entries (account_id);
