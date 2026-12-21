import json
import sqlite3

import pytest

from pr_behavior_diff.db_diff import db_rules_from_config, diff_tables, snapshot_tables
from pr_behavior_diff.fixtures import load_fixtures
from pr_behavior_diff.replay import replay_pair
from pr_behavior_diff.report import main as report_main
from sample_service.app import create_app
from tests.live import LiveServer


def load_db_rules():
    with open("env/db_rules.json", encoding="utf-8") as handle:
        return db_rules_from_config(json.load(handle))


def seed_database(path):
    with open("env/seed.sql", encoding="utf-8") as handle:
        script = handle.read()
    conn = sqlite3.connect(path)
    conn.executescript(script)
    conn.commit()
    conn.close()


@pytest.fixture
def replayed(tmp_path):
    old_path = tmp_path / "old.db"
    new_path = tmp_path / "new.db"
    seed_database(old_path)
    seed_database(new_path)
    old = LiveServer(create_app("sqlite:///" + str(old_path)))
    new = LiveServer(create_app("sqlite:///" + str(new_path)))
    old.start()
    new.start()
    fixtures = load_fixtures("fixtures/requests.jsonl")
    pairs = replay_pair(old.url, new.url, fixtures)
    old.stop()
    new.stop()
    return tmp_path, pairs


def test_same_code_gives_identical_tables(replayed):
    base, _ = replayed
    rules = load_db_rules()
    old = snapshot_tables("sqlite:///" + str(base / "old.db"), rules)
    new = snapshot_tables("sqlite:///" + str(base / "new.db"), rules)
    assert len(old["orders"]) > 5
    assert diff_tables(old, new, rules) == []


def test_a_wrong_write_in_new_shows_up_as_one_postgres_item(replayed):
    base, _ = replayed
    conn = sqlite3.connect(base / "new.db")
    conn.execute("UPDATE ledger_entries SET amount_cents=1 WHERE kind='REFUND'")
    conn.commit()
    conn.close()
    rules = load_db_rules()
    old = snapshot_tables("sqlite:///" + str(base / "old.db"), rules)
    new = snapshot_tables("sqlite:///" + str(base / "new.db"), rules)
    items = diff_tables(old, new, rules)
    assert len(items) >= 1
    for item in items:
        assert item.layer == "postgres"
        assert item.target.startswith("ledger_entries")
        assert item.target.endswith(".amount_cents")


def test_cli_with_database_rules_end_to_end(replayed, capsys):
    base, pairs = replayed
    rows = []
    for pair in pairs:
        rows.append(
            {
                "request_id": pair.request_id,
                "old": pair.old.__dict__,
                "new": pair.new.__dict__,
            }
        )
    pairs_path = base / "pairs.json"
    pairs_path.write_text(json.dumps(rows))
    code = report_main(
        [
            "--pairs",
            str(pairs_path),
            "--old-db",
            "sqlite:///" + str(base / "old.db"),
            "--new-db",
            "sqlite:///" + str(base / "new.db"),
            "--db-rules",
            "env/db_rules.json",
            "--out-dir",
            str(base / "out"),
        ]
    )
    assert code == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary == {"status": "PASSED_NO_DIFF", "differences": 0}
    data = json.loads((base / "out" / "report.json").read_text())
    assert data["requests"] == 13
    assert data["llm_calls"] == 0
