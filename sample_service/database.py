import os

from sqlalchemy import create_engine, text


def get_database_url():
    default_url = "sqlite:///sample_service.db"
    return os.environ.get("DATABASE_URL", default_url)


def make_engine(url=None):
    if url is None:
        url = get_database_url()
    return create_engine(url)


def create_tables(engine):
    with engine.begin() as conn:
        for statement in SCHEMA:
            conn.execute(text(statement))


SCHEMA = [
    """
    CREATE TABLE IF NOT EXISTS orders (
        order_id TEXT PRIMARY KEY,
        customer_id TEXT NOT NULL,
        status TEXT NOT NULL,
        total_cents INTEGER NOT NULL,
        items_json TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS payments (
        payment_id TEXT PRIMARY KEY,
        order_id TEXT NOT NULL,
        amount_cents INTEGER NOT NULL,
        status TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS ledger_entries (
        entry_id TEXT PRIMARY KEY,
        order_id TEXT NOT NULL,
        kind TEXT NOT NULL,
        amount_cents INTEGER NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
]
