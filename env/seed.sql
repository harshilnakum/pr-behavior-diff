CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL,
    status TEXT NOT NULL,
    total_cents INTEGER NOT NULL,
    items_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS payments (
    payment_id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL,
    amount_cents INTEGER NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ledger_entries (
    entry_id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    amount_cents INTEGER NOT NULL,
    created_at TEXT NOT NULL
);

INSERT INTO orders VALUES
(
    'seed-order-001', 'c-100', 'CREATED', 1500,
    '[{"sku": "pen", "quantity": 2, "unit_price_cents": 150}, {"sku": "book", "quantity": 1, "unit_price_cents": 1200}]',
    '2026-01-05T10:00:00+00:00', '2026-01-05T10:00:00+00:00'
),
(
    'seed-order-002', 'c-100', 'PAID', 2400,
    '[{"sku": "keyboard", "quantity": 1, "unit_price_cents": 2400}]',
    '2026-01-05T11:00:00+00:00', '2026-01-05T11:05:00+00:00'
),
(
    'seed-order-003', 'c-200', 'REFUNDED', 900,
    '[{"sku": "cable", "quantity": 3, "unit_price_cents": 300}]',
    '2026-01-06T09:00:00+00:00', '2026-01-06T15:30:00+00:00'
),
(
    'seed-order-004', 'c-300', 'CANCELLED', 500,
    '[{"sku": "sticker", "quantity": 5, "unit_price_cents": 100}]',
    '2026-01-06T12:00:00+00:00', '2026-01-06T12:10:00+00:00'
),
(
    'seed-order-005', 'c-200', 'PAID', 3000,
    '[{"sku": "mouse", "quantity": 2, "unit_price_cents": 1500}]',
    '2026-01-07T08:00:00+00:00', '2026-01-07T08:02:00+00:00'
);

INSERT INTO payments VALUES
(
    'seed-payment-001', 'seed-order-002', 2400, 'SETTLED',
    '2026-01-05T11:05:00+00:00'
),
(
    'seed-payment-002', 'seed-order-003', 900, 'REFUNDED',
    '2026-01-06T09:05:00+00:00'
),
(
    'seed-payment-003', 'seed-order-005', 3000, 'SETTLED',
    '2026-01-07T08:02:00+00:00'
);

INSERT INTO ledger_entries VALUES
(
    'seed-entry-001', 'seed-order-002', 'PAYMENT', 2400,
    '2026-01-05T11:05:00+00:00'
),
(
    'seed-entry-002', 'seed-order-003', 'PAYMENT', 900,
    '2026-01-06T09:05:00+00:00'
),
(
    'seed-entry-003', 'seed-order-003', 'REFUND', -900,
    '2026-01-06T15:30:00+00:00'
),
(
    'seed-entry-004', 'seed-order-005', 'PAYMENT', 3000,
    '2026-01-07T08:02:00+00:00'
);
