import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sample_service.app import create_app

SEED_PATH = Path(__file__).parent.parent / "env" / "seed.sql"


@pytest.fixture
def seeded_path(tmp_path):
    path = tmp_path / "seeded.db"
    conn = sqlite3.connect(path)
    conn.executescript(SEED_PATH.read_text())
    conn.commit()
    conn.close()
    return path


@pytest.fixture
def client(seeded_path):
    return TestClient(create_app("sqlite:///" + str(seeded_path)))


def count_rows(path, table):
    conn = sqlite3.connect(path)
    row = conn.execute("SELECT COUNT(*) FROM " + table).fetchone()
    conn.close()
    return row[0]


def test_seed_loads_expected_rows(seeded_path):
    assert count_rows(seeded_path, "orders") == 5
    assert count_rows(seeded_path, "payments") == 3
    assert count_rows(seeded_path, "ledger_entries") == 4


def test_seed_covers_every_order_status(seeded_path):
    conn = sqlite3.connect(seeded_path)
    rows = conn.execute("SELECT DISTINCT status FROM orders")
    statuses = set()
    for row in rows:
        statuses.add(row[0])
    conn.close()
    expected = {"CREATED", "PAID", "REFUNDED", "CANCELLED"}
    assert statuses == expected


def test_seed_ledger_matches_order_status(seeded_path):
    conn = sqlite3.connect(seeded_path)
    query = (
        "SELECT o.order_id, o.status, o.total_cents, "
        "COALESCE(SUM(l.amount_cents), 0) "
        "FROM orders o LEFT JOIN ledger_entries l "
        "ON l.order_id = o.order_id GROUP BY o.order_id"
    )
    for order_id, status, total, ledger_sum in conn.execute(query):
        if status == "PAID":
            assert ledger_sum == total, order_id
        else:
            assert ledger_sum == 0, order_id
    conn.close()


def test_seed_order_totals_match_items(client):
    for number in range(1, 6):
        order_id = "seed-order-00" + str(number)
        order = client.get("/orders/" + order_id).json()
        total = 0
        for item in order["items"]:
            total += item["quantity"] * item["unit_price_cents"]
        assert total == order["total_cents"], order_id


def test_app_reads_a_seeded_paid_order(client):
    response = client.get("/orders/seed-order-002")
    assert response.status_code == 200
    order = response.json()
    assert order["status"] == "PAID"
    assert len(order["payments"]) == 1
    assert order["payments"][0]["status"] == "SETTLED"


def test_app_can_pay_a_seeded_created_order(client):
    response = client.post("/orders/seed-order-001/pay")
    assert response.status_code == 200
    assert response.json()["status"] == "PAID"


def test_app_can_refund_a_seeded_paid_order(client):
    response = client.post("/orders/seed-order-005/refund")
    assert response.status_code == 200
    assert response.json()["status"] == "REFUNDED"


def test_app_rejects_pay_on_a_seeded_cancelled_order(client):
    response = client.post("/orders/seed-order-004/pay")
    assert response.status_code == 409
