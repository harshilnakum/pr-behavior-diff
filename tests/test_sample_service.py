import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from sample_service.app import create_app

ITEMS = [
    {"sku": "pen", "quantity": 2, "unit_price_cents": 150},
    {"sku": "book", "quantity": 1, "unit_price_cents": 1200},
]


@pytest.fixture
def client(tmp_path):
    url = "sqlite:///" + str(tmp_path / "test.db")
    return TestClient(create_app(url))


def make_order(client):
    body = {"customer_id": "c1", "items": ITEMS}
    return client.post("/orders", json=body).json()


def ledger_kinds(client, order_id):
    query = text(
        "SELECT kind, amount_cents FROM ledger_entries "
        "WHERE order_id = :order_id ORDER BY created_at"
    )
    with client.app.state.engine.connect() as conn:
        rows = conn.execute(query, {"order_id": order_id})
        entries = []
        for row in rows:
            entries.append((row[0], row[1]))
        return entries


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_create_order_sums_items(client):
    body = {"customer_id": "c1", "items": ITEMS}
    response = client.post("/orders", json=body)
    assert response.status_code == 201
    order = response.json()
    assert order["status"] == "CREATED"
    assert order["total_cents"] == 1500
    assert order["payments"] == []


def test_create_order_rejects_empty_items(client):
    body = {"customer_id": "c1", "items": []}
    response = client.post("/orders", json=body)
    assert response.status_code == 422


def test_create_order_rejects_bad_quantity(client):
    item = {"sku": "pen", "quantity": 0, "unit_price_cents": 1}
    body = {"customer_id": "c1", "items": [item]}
    response = client.post("/orders", json=body)
    assert response.status_code == 422


def test_pay_order_settles_and_writes_ledger(client):
    order = make_order(client)
    order_id = order["order_id"]
    response = client.post("/orders/" + order_id + "/pay")
    assert response.status_code == 200
    paid = response.json()
    assert paid["status"] == "PAID"
    assert paid["payments"][0]["status"] == "SETTLED"
    assert paid["payments"][0]["amount_cents"] == 1500
    assert ledger_kinds(client, order_id) == [("PAYMENT", 1500)]


def test_pay_twice_conflicts(client):
    order_id = make_order(client)["order_id"]
    client.post("/orders/" + order_id + "/pay")
    response = client.post("/orders/" + order_id + "/pay")
    assert response.status_code == 409


def test_refund_reverses_payment(client):
    order_id = make_order(client)["order_id"]
    client.post("/orders/" + order_id + "/pay")
    response = client.post("/orders/" + order_id + "/refund")
    assert response.status_code == 200
    refunded = response.json()
    assert refunded["status"] == "REFUNDED"
    assert refunded["payments"][0]["status"] == "REFUNDED"
    kinds = ledger_kinds(client, order_id)
    assert kinds == [("PAYMENT", 1500), ("REFUND", -1500)]


def test_refund_unpaid_order_conflicts(client):
    order_id = make_order(client)["order_id"]
    response = client.post("/orders/" + order_id + "/refund")
    assert response.status_code == 409


def test_cancel_created_order(client):
    order_id = make_order(client)["order_id"]
    response = client.delete("/orders/" + order_id)
    assert response.status_code == 200
    assert response.json()["status"] == "CANCELLED"


def test_cancel_paid_order_conflicts(client):
    order_id = make_order(client)["order_id"]
    client.post("/orders/" + order_id + "/pay")
    response = client.delete("/orders/" + order_id)
    assert response.status_code == 409


def test_unknown_order_is_404(client):
    assert client.get("/orders/missing").status_code == 404
    assert client.post("/orders/missing/pay").status_code == 404
    assert client.post("/orders/missing/refund").status_code == 404
    assert client.delete("/orders/missing").status_code == 404


def test_test_timestamp_header_sets_clock(client):
    headers = {"X-Test-Timestamp": "2026-01-01T00:00:00+00:00"}
    body = {"customer_id": "c1", "items": ITEMS}
    response = client.post("/orders", json=body, headers=headers)
    created_at = response.json()["created_at"]
    assert created_at == "2026-01-01T00:00:00+00:00"
