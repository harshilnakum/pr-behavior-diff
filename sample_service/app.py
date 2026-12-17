import json
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, FastAPI, HTTPException, Request
from sqlalchemy import text

from sample_service.database import create_tables, make_engine
from sample_service.schemas import CreateOrderRequest

router = APIRouter()


def create_app(database_url=None):
    engine = make_engine(database_url)
    create_tables(engine)
    app = FastAPI(title="sample_service")
    app.state.engine = engine
    app.include_router(router)
    return app


@router.get("/health")
def health(request: Request):
    with request.app.state.engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return {"status": "ok"}


@router.post("/orders", status_code=201)
def create_order(body: CreateOrderRequest, request: Request):
    now = get_timestamp(request)
    order_id = new_id()
    total_cents = 0
    items = []
    for item in body.items:
        total_cents += item.quantity * item.unit_price_cents
        items.append(item.model_dump())
    row = {
        "order_id": order_id,
        "customer_id": body.customer_id,
        "status": "CREATED",
        "total_cents": total_cents,
        "items_json": json.dumps(items),
        "created_at": now,
        "updated_at": now,
    }
    with request.app.state.engine.begin() as conn:
        conn.execute(text(INSERT_ORDER), row)
        return build_view(conn, order_id)


@router.post("/orders/{order_id}/pay")
def pay_order(order_id: str, request: Request):
    now = get_timestamp(request)
    with request.app.state.engine.begin() as conn:
        order = require_order(conn, order_id)
        if order["status"] != "CREATED":
            raise HTTPException(409, "order is not payable")
        amount = order["total_cents"]
        insert_payment(conn, order_id, amount, "SETTLED", now)
        insert_ledger_entry(conn, order_id, "PAYMENT", amount, now)
        update_order_status(conn, order_id, "PAID", now)
        return build_view(conn, order_id)


@router.post("/orders/{order_id}/refund")
def refund_order(order_id: str, request: Request):
    now = get_timestamp(request)
    with request.app.state.engine.begin() as conn:
        order = require_order(conn, order_id)
        if order["status"] != "PAID":
            raise HTTPException(409, "order is not refundable")
        amount = order["total_cents"]
        conn.execute(text(MARK_REFUNDED), {"order_id": order_id})
        insert_ledger_entry(conn, order_id, "REFUND", -amount, now)
        update_order_status(conn, order_id, "REFUNDED", now)
        return build_view(conn, order_id)


@router.get("/orders/{order_id}")
def get_order(order_id: str, request: Request):
    with request.app.state.engine.connect() as conn:
        require_order(conn, order_id)
        return build_view(conn, order_id)


@router.delete("/orders/{order_id}")
def cancel_order(order_id: str, request: Request):
    now = get_timestamp(request)
    with request.app.state.engine.begin() as conn:
        order = require_order(conn, order_id)
        if order["status"] != "CREATED":
            raise HTTPException(409, "order is not cancellable")
        update_order_status(conn, order_id, "CANCELLED", now)
        return build_view(conn, order_id)


def get_timestamp(request):
    header = request.headers.get("X-Test-Timestamp")
    if header:
        return header
    now = datetime.now(UTC)
    return now.isoformat(timespec="seconds")


def new_id():
    return str(uuid.uuid4())


def fetch_order(conn, order_id):
    params = {"order_id": order_id}
    result = conn.execute(text(SELECT_ORDER), params)
    row = result.mappings().first()
    if row is None:
        return None
    order = dict(row)
    order["items"] = json.loads(order.pop("items_json"))
    return order


def require_order(conn, order_id):
    order = fetch_order(conn, order_id)
    if order is None:
        raise HTTPException(404, "order not found")
    return order


def build_view(conn, order_id):
    order = fetch_order(conn, order_id)
    params = {"order_id": order_id}
    result = conn.execute(text(SELECT_PAYMENTS), params)
    payments = []
    for row in result.mappings():
        payments.append(dict(row))
    order["payments"] = payments
    return order


def insert_payment(conn, order_id, amount, status, now):
    params = {
        "payment_id": new_id(),
        "order_id": order_id,
        "amount_cents": amount,
        "status": status,
        "created_at": now,
    }
    conn.execute(text(INSERT_PAYMENT), params)


def insert_ledger_entry(conn, order_id, kind, amount, now):
    params = {
        "entry_id": new_id(),
        "order_id": order_id,
        "kind": kind,
        "amount_cents": amount,
        "created_at": now,
    }
    conn.execute(text(INSERT_LEDGER_ENTRY), params)


def update_order_status(conn, order_id, status, now):
    params = {
        "order_id": order_id,
        "status": status,
        "updated_at": now,
    }
    conn.execute(text(UPDATE_ORDER_STATUS), params)


INSERT_ORDER = """
INSERT INTO orders (
    order_id, customer_id, status, total_cents,
    items_json, created_at, updated_at
) VALUES (
    :order_id, :customer_id, :status, :total_cents,
    :items_json, :created_at, :updated_at
)
"""

SELECT_ORDER = "SELECT * FROM orders WHERE order_id = :order_id"

SELECT_PAYMENTS = """
SELECT payment_id, amount_cents, status, created_at
FROM payments WHERE order_id = :order_id
ORDER BY created_at, payment_id
"""

INSERT_PAYMENT = """
INSERT INTO payments (
    payment_id, order_id, amount_cents, status, created_at
) VALUES (
    :payment_id, :order_id, :amount_cents, :status, :created_at
)
"""

INSERT_LEDGER_ENTRY = """
INSERT INTO ledger_entries (
    entry_id, order_id, kind, amount_cents, created_at
) VALUES (
    :entry_id, :order_id, :kind, :amount_cents, :created_at
)
"""

UPDATE_ORDER_STATUS = """
UPDATE orders SET status = :status, updated_at = :updated_at
WHERE order_id = :order_id
"""

MARK_REFUNDED = """
UPDATE payments SET status = 'REFUNDED'
WHERE order_id = :order_id
"""
