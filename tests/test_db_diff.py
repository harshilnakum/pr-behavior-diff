import os
import sqlite3

import pytest
from sqlalchemy import create_engine, text

from pr_behavior_diff.db_diff import (
    DbDiffError,
    DbRulesError,
    TableRule,
    db_rules_from_config,
    diff_tables,
    snapshot_tables,
)

ORDER_RULE = TableRule(
    ["customer_id", "created_at"],
    ["order_id", "updated_at"],
)


def order(order_id, customer, created, status="CREATED", total=100):
    return {
        "order_id": order_id,
        "customer_id": customer,
        "created_at": created,
        "updated_at": created,
        "status": status,
        "total_cents": total,
    }


def rules():
    return {"orders": ORDER_RULE}


def test_same_rows_give_no_items():
    old = {"orders": [order("a1", "c1", "t1")]}
    new = {"orders": [order("b9", "c1", "t1")]}
    assert diff_tables(old, new, rules()) == []


def test_random_ids_do_not_matter():
    old = {"orders": [order("a1", "c1", "t1"), order("a2", "c2", "t2")]}
    new = {"orders": [order("z2", "c2", "t2"), order("z1", "c1", "t1")]}
    assert diff_tables(old, new, rules()) == []


def test_changed_column_is_one_modified_item():
    old = {"orders": [order("a1", "c1", "t1", "PAID")]}
    new = {"orders": [order("b1", "c1", "t1", "CANCELLED")]}
    items = diff_tables(old, new, rules())
    assert len(items) == 1
    assert items[0].layer == "postgres"
    assert items[0].change_type == "modified"
    assert items[0].target == "orders[customer_id=c1,created_at=t1].status"
    assert items[0].old_value == "PAID"
    assert items[0].new_value == "CANCELLED"


def test_two_changed_columns_give_two_items_in_column_order():
    old = {"orders": [order("a1", "c1", "t1", "PAID", 100)]}
    new = {"orders": [order("b1", "c1", "t1", "REFUNDED", 90)]}
    items = diff_tables(old, new, rules())
    targets = []
    for item in items:
        targets.append(item.target.split(".")[-1])
    assert targets == ["status", "total_cents"]


def test_ignored_column_changes_are_not_reported():
    old = {"orders": [order("a1", "c1", "t1")]}
    new_row = order("b1", "c1", "t1")
    new_row["updated_at"] = "later"
    assert diff_tables(old, {"orders": [new_row]}, rules()) == []


def test_row_only_in_new_is_added_without_ignored_columns():
    old = {"orders": []}
    new = {"orders": [order("b1", "c1", "t1")]}
    items = diff_tables(old, new, rules())
    assert len(items) == 1
    assert items[0].change_type == "added"
    assert items[0].target == "orders[customer_id=c1,created_at=t1]"
    assert items[0].old_value is None
    assert "order_id" not in items[0].new_value
    assert items[0].new_value["status"] == "CREATED"


def test_row_only_in_old_is_removed():
    old = {"orders": [order("a1", "c1", "t1")]}
    items = diff_tables(old, {"orders": []}, rules())
    assert len(items) == 1
    assert items[0].change_type == "removed"
    assert items[0].new_value is None


def test_column_only_in_new_is_added_item():
    old = {"orders": [order("a1", "c1", "t1")]}
    new_row = order("b1", "c1", "t1")
    new_row["currency"] = "USD"
    items = diff_tables(old, {"orders": [new_row]}, rules())
    assert len(items) == 1
    assert items[0].change_type == "added"
    assert items[0].target.endswith(".currency")
    assert items[0].new_value == "USD"


def test_ids_run_in_order_across_tables():
    two_rules = {
        "orders": ORDER_RULE,
        "payments": TableRule(["created_at"], []),
    }
    old = {"orders": [], "payments": []}
    new = {
        "orders": [order("b1", "c1", "t1")],
        "payments": [{"created_at": "t1", "amount_cents": 5}],
    }
    items = diff_tables(old, new, two_rules)
    ids = []
    for item in items:
        ids.append(item.diff_id)
    assert ids == ["PG-001", "PG-002"]
    assert items[0].target.startswith("orders")
    assert items[1].target.startswith("payments")


def test_items_are_sorted_by_key_not_input_order():
    old = {"orders": []}
    new = {"orders": [order("b2", "c2", "t2"), order("b1", "c1", "t1")]}
    items = diff_tables(old, new, rules())
    assert items[0].target == "orders[customer_id=c1,created_at=t1]"
    assert items[1].target == "orders[customer_id=c2,created_at=t2]"


def test_duplicate_key_in_old_fails_fast():
    rows = [order("a1", "c1", "t1"), order("a2", "c1", "t1")]
    with pytest.raises(DbDiffError, match="old orders has two rows"):
        diff_tables({"orders": rows}, {"orders": []}, rules())


def test_duplicate_key_in_new_fails_fast():
    rows = [order("a1", "c1", "t1"), order("a2", "c1", "t1")]
    with pytest.raises(DbDiffError, match="new orders has two rows"):
        diff_tables({"orders": []}, {"orders": rows}, rules())


def test_missing_key_column_fails_fast():
    row = order("a1", "c1", "t1")
    del row["customer_id"]
    with pytest.raises(DbDiffError, match="no column customer_id"):
        diff_tables({"orders": [row]}, {"orders": []}, rules())


def test_table_missing_from_snapshot_counts_as_empty():
    new = {"orders": [order("b1", "c1", "t1")]}
    items = diff_tables({}, new, rules())
    assert len(items) == 1


def test_config_builds_rules():
    config = {
        "tables": {
            "orders": {
                "business_key": ["customer_id", "created_at"],
                "ignore_columns": ["order_id"],
            }
        }
    }
    built = db_rules_from_config(config)
    assert built["orders"].business_key == ["customer_id", "created_at"]
    assert built["orders"].ignore_columns == ["order_id"]


def test_config_without_ignore_columns_is_fine():
    config = {"tables": {"orders": {"business_key": ["customer_id"]}}}
    assert db_rules_from_config(config)["orders"].ignore_columns == []


@pytest.mark.parametrize(
    "config",
    [
        None,
        [],
        {},
        {"tables": {}},
        {"tables": [], "extra": 1},
        {"tables": {"orders": []}},
        {"tables": {"orders": {}}},
        {"tables": {"orders": {"business_key": []}}},
        {"tables": {"orders": {"business_key": "id"}}},
        {"tables": {"orders": {"business_key": [1]}}},
        {"tables": {"orders;drop": {"business_key": ["id"]}}},
        {"tables": {"orders": {"business_key": ["a b"]}}},
        {"tables": {"orders": {"business_key": ["id"], "other": 1}}},
        {"tables": {"orders": {"business_key": ["id"], "ignore_columns": ["id"]}}},
    ],
)
def test_bad_config_is_rejected(config):
    with pytest.raises(DbRulesError):
        db_rules_from_config(config)


def make_sqlite(path):
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE orders (order_id TEXT PRIMARY KEY,"
        " customer_id TEXT, created_at TEXT, status TEXT)"
    )
    conn.execute("INSERT INTO orders VALUES ('a1', 'c1', 't1', 'PAID')")
    conn.execute("INSERT INTO orders VALUES ('a2', 'c2', 't2', 'CREATED')")
    conn.commit()
    conn.close()


def test_snapshot_reads_rows_from_sqlite(tmp_path):
    path = tmp_path / "one.db"
    make_sqlite(path)
    tables = snapshot_tables("sqlite:///" + str(path), rules())
    assert len(tables["orders"]) == 2
    assert tables["orders"][0]["customer_id"] == "c1"


def test_snapshot_then_diff_finds_the_change(tmp_path):
    old_path = tmp_path / "old.db"
    new_path = tmp_path / "new.db"
    make_sqlite(old_path)
    make_sqlite(new_path)
    conn = sqlite3.connect(new_path)
    conn.execute("UPDATE orders SET status='REFUNDED' WHERE order_id='a1'")
    conn.commit()
    conn.close()
    old = snapshot_tables("sqlite:///" + str(old_path), rules())
    new = snapshot_tables("sqlite:///" + str(new_path), rules())
    items = diff_tables(old, new, rules())
    assert len(items) == 1
    assert items[0].target == "orders[customer_id=c1,created_at=t1].status"


def test_snapshot_of_missing_table_raises(tmp_path):
    path = tmp_path / "empty.db"
    sqlite3.connect(path).close()
    with pytest.raises(Exception, match="orders"):
        snapshot_tables("sqlite:///" + str(path), rules())


@pytest.mark.skipif(
    "TEST_DATABASE_URL" not in os.environ,
    reason="needs TEST_DATABASE_URL",
)
def test_snapshot_reads_postgres():
    url = os.environ["TEST_DATABASE_URL"]
    url = url.replace("postgresql://", "postgresql+psycopg://")
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS orders"))
        conn.execute(
            text(
                "CREATE TABLE orders (order_id TEXT, customer_id TEXT,"
                " created_at TIMESTAMPTZ, total NUMERIC)"
            )
        )
        conn.execute(
            text(
                "INSERT INTO orders VALUES"
                " ('a1', 'c1', '2026-01-05T10:00:00+00', 12.50)"
            )
        )
    tables = snapshot_tables(url, rules())
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE orders"))
    engine.dispose()
    row = tables["orders"][0]
    assert isinstance(row["created_at"], str)
    assert isinstance(row["total"], str)
    assert row["customer_id"] == "c1"
