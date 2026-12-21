import json
import sqlite3

import pytest

from pr_behavior_diff.models import DiffItem
from pr_behavior_diff.report import (
    STATUS_DIFFS,
    STATUS_NO_DIFF,
    BehaviorDiffReport,
    build_report,
    main,
    needs_review,
    render_markdown,
    write_report,
)


def item(diff_id="HTTP-001", layer="http", old="a", new="b"):
    return DiffItem(
        diff_id=diff_id,
        layer=layer,
        target="r1 $.status",
        change_type="modified",
        old_value=old,
        new_value=new,
        triggering_request_id="r1",
    )


def test_no_items_means_passed_with_zero_llm_calls():
    report = build_report(13, [])
    assert report.status == STATUS_NO_DIFF
    assert report.llm_calls == 0
    assert report.diffs == []
    assert report.requests == 13
    assert needs_review(report) is False


def test_any_item_means_diffs_found():
    report = build_report(13, [item()])
    assert report.status == STATUS_DIFFS
    assert needs_review(report) is True


def test_counts_are_split_by_layer():
    items = [item("HTTP-001"), item("HTTP-002"), item("PG-001", "postgres")]
    report = build_report(5, items)
    assert report.counts == {"http": 2, "postgres": 1, "kafka": 0}


def test_empty_report_counts_every_layer_as_zero():
    report = build_report(0, [])
    assert report.counts == {"http": 0, "postgres": 0, "kafka": 0}


def test_report_json_round_trips():
    report = build_report(3, [item(old={"a": [1, 2]}, new=None)])
    text = report.model_dump_json()
    again = BehaviorDiffReport.model_validate_json(text)
    assert again == report


def test_markdown_for_clean_run_has_no_table():
    text = render_markdown(build_report(13, []))
    assert "Status: PASSED_NO_DIFF" in text
    assert "Requests replayed: 13" in text
    assert "Differences: 0" in text
    assert "LLM calls: 0" in text
    assert "| ID |" not in text


def test_markdown_lists_differences_with_layer_counts():
    items = [item("HTTP-001"), item("PG-001", "postgres")]
    text = render_markdown(build_report(4, items))
    assert "Differences: 2 (http 1, postgres 1)" in text
    assert "| HTTP-001 | http | r1 $.status | modified |" in text
    assert "| PG-001 | postgres |" in text


def test_markdown_shows_missing_side_as_dash():
    text = render_markdown(build_report(1, [item(old=None, new=5)]))
    assert "| - | 5 |" in text


def test_markdown_escapes_pipes_in_values():
    text = render_markdown(build_report(1, [item(old="a|b", new="c")]))
    assert '"a\\|b"' in text


def test_markdown_shortens_long_values():
    text = render_markdown(build_report(1, [item(old="x" * 200)]))
    assert "x" * 200 not in text
    assert "..." in text


def test_markdown_caps_table_rows():
    items = []
    for i in range(60):
        items.append(item("HTTP-" + str(i + 1).zfill(3)))
    text = render_markdown(build_report(1, items))
    assert "| HTTP-050 |" in text
    assert "| HTTP-051 |" not in text
    assert "10 more in report.json" in text


def test_write_report_creates_both_files(tmp_path):
    report = build_report(2, [item()])
    json_path, markdown_path = write_report(report, tmp_path / "out" / "deep")
    data = json.loads(open(json_path, encoding="utf-8").read())
    assert data["status"] == STATUS_DIFFS
    assert data["diffs"][0]["diff_id"] == "HTTP-001"
    assert open(markdown_path, encoding="utf-8").read().startswith("# Behavior")


def result_row(request_id, status):
    return {
        "request_id": request_id,
        "method": "GET",
        "path": "/orders/x",
        "status": status,
        "body": {"ok": True},
        "latency_ms": 1.5,
    }


def pair_row(request_id, old_status, new_status):
    return {
        "request_id": request_id,
        "old": result_row(request_id, old_status),
        "new": result_row(request_id, new_status),
    }


def write_pairs(path, rows):
    path.write_text(json.dumps(rows))
    return str(path)


def test_cli_clean_run_writes_passed_report(tmp_path, capsys):
    pairs = write_pairs(tmp_path / "p.json", [pair_row("r1", 200, 200)])
    code = main(["--pairs", pairs, "--out-dir", str(tmp_path / "out")])
    assert code == 0
    assert json.loads(capsys.readouterr().out) == {
        "status": STATUS_NO_DIFF,
        "differences": 0,
    }
    data = json.loads((tmp_path / "out" / "report.json").read_text())
    assert data["llm_calls"] == 0
    assert data["requests"] == 1


def test_cli_status_change_is_reported(tmp_path, capsys):
    pairs = write_pairs(tmp_path / "p.json", [pair_row("r1", 200, 500)])
    code = main(["--pairs", pairs, "--out-dir", str(tmp_path / "out")])
    assert code == 0
    assert json.loads(capsys.readouterr().out)["differences"] == 1


def test_cli_rejects_partial_database_arguments(tmp_path, capsys):
    pairs = write_pairs(tmp_path / "p.json", [])
    code = main(["--pairs", pairs, "--out-dir", str(tmp_path), "--old-db", "sqlite://"])
    assert code == 2
    assert "together" in capsys.readouterr().err


def test_cli_missing_pairs_file_exits_two(tmp_path, capsys):
    missing = str(tmp_path / "none.json")
    code = main(["--pairs", missing, "--out-dir", str(tmp_path)])
    assert code == 2


def make_orders_db(path, status):
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE orders (order_id TEXT, customer_id TEXT,"
        " created_at TEXT, status TEXT)"
    )
    conn.execute("INSERT INTO orders VALUES ('x', 'c1', 't1', ?)", (status,))
    conn.commit()
    conn.close()


@pytest.fixture
def db_setup(tmp_path):
    make_orders_db(tmp_path / "old.db", "PAID")
    make_orders_db(tmp_path / "new.db", "REFUNDED")
    rules = {
        "tables": {
            "orders": {
                "business_key": ["customer_id", "created_at"],
                "ignore_columns": ["order_id"],
            }
        }
    }
    (tmp_path / "db.json").write_text(json.dumps(rules))
    return tmp_path


def db_args(base, pairs):
    return [
        "--pairs",
        pairs,
        "--old-db",
        "sqlite:///" + str(base / "old.db"),
        "--new-db",
        "sqlite:///" + str(base / "new.db"),
        "--db-rules",
        str(base / "db.json"),
        "--out-dir",
        str(base / "out"),
    ]


def test_cli_adds_database_differences(db_setup, capsys):
    pairs = write_pairs(db_setup / "p.json", [pair_row("r1", 200, 200)])
    code = main(db_args(db_setup, pairs))
    assert code == 0
    assert json.loads(capsys.readouterr().out)["differences"] == 1
    data = json.loads((db_setup / "out" / "report.json").read_text())
    assert data["counts"]["postgres"] == 1
    assert data["diffs"][0]["diff_id"] == "PG-001"


def test_cli_same_databases_give_zero_differences(db_setup, capsys):
    make_orders_db(db_setup / "new2.db", "PAID")
    pairs = write_pairs(db_setup / "p.json", [pair_row("r1", 200, 200)])
    args = db_args(db_setup, pairs)
    args[args.index("--new-db") + 1] = "sqlite:///" + str(db_setup / "new2.db")
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["status"] == STATUS_NO_DIFF


def test_cli_bad_database_url_exits_two(db_setup, capsys):
    pairs = write_pairs(db_setup / "p.json", [])
    args = db_args(db_setup, pairs)
    args[args.index("--old-db") + 1] = "sqlite:////no/such/dir/x.db"
    assert main(args) == 2


def test_cli_duplicate_business_key_exits_two(db_setup, capsys):
    conn = sqlite3.connect(db_setup / "new.db")
    conn.execute("INSERT INTO orders VALUES ('y', 'c1', 't1', 'PAID')")
    conn.commit()
    conn.close()
    pairs = write_pairs(db_setup / "p.json", [])
    assert main(db_args(db_setup, pairs)) == 2
    assert "two rows" in capsys.readouterr().err
