import json
import os
import sqlite3
from pathlib import Path

import pytest

from pr_behavior_diff.db_diff import TableRule
from pr_behavior_diff.mcp_tools import (
    BAD_OFFSET,
    CLOSE_TAG,
    DB_NOT_CONFIGURED,
    DB_UNAVAILABLE,
    MAX_BODY_CHARS,
    MAX_DIFF_CHARS,
    MAX_FILES,
    NO_PR_CONTEXT,
    OPEN_TAG,
    PATH_NOT_IN_PR,
    TABLE_NOT_FOUND,
    PrEventError,
    ToolBox,
    compare_columns,
    load_pr_event,
    read_pr_event,
    wrap,
)

DATA = Path(__file__).parent / "data" / "pr_event.json"
RULES = {"orders": TableRule(["customer_id"], ["order_id"])}


@pytest.fixture
def box():
    return ToolBox(load_pr_event(DATA), RULES)


def make_event(body="b", count=1, patch="x"):
    files = []
    for i in range(count):
        files.append(
            {
                "filename": "f" + str(i) + ".py",
                "status": "modified",
                "additions": 1,
                "deletions": 0,
                "patch": patch,
            }
        )
    return read_pr_event({"title": "t", "body": body, "files": files})


def test_pr_context_lists_files_without_patches(box):
    result = box.git_get_pr_context()
    assert result["total_files"] == 3
    assert result["files_truncated"] is False
    paths = []
    for item in result["changed_files"]:
        paths.append(item["path"])
        assert "patch" not in item
    assert paths == ["sample_service/app.py", "docs/notes.md", "assets/logo.png"]
    assert result["changed_files"][0]["additions"] == 3
    assert result["changed_files"][2]["patch_chars"] == 0


def test_pr_text_is_wrapped_as_untrusted(box):
    result = box.git_get_pr_context()
    assert result["title"].startswith(OPEN_TAG)
    assert result["title"].endswith(CLOSE_TAG)
    assert "Round refund amounts" in result["title"]
    assert result["body"].startswith(OPEN_TAG)


def test_body_is_cut_at_4000_characters():
    box = ToolBox(make_event(body="x" * 5000), RULES)
    result = box.git_get_pr_context()
    assert result["body_truncated"] is True
    inner = result["body"][len(OPEN_TAG) : -len(CLOSE_TAG)]
    assert len(inner) == MAX_BODY_CHARS


def test_short_body_is_not_marked_truncated():
    box = ToolBox(make_event(body="x" * MAX_BODY_CHARS), RULES)
    assert box.git_get_pr_context()["body_truncated"] is False


def test_file_list_is_cut_at_100():
    box = ToolBox(make_event(count=130), RULES)
    result = box.git_get_pr_context()
    assert len(result["changed_files"]) == MAX_FILES
    assert result["total_files"] == 130
    assert result["files_truncated"] is True


def test_empty_body_becomes_empty_text():
    event = read_pr_event({"title": "t", "body": None, "files": []})
    box = ToolBox(event, RULES)
    assert box.git_get_pr_context()["body"] == OPEN_TAG + CLOSE_TAG


def test_file_diff_returns_the_wrapped_patch(box):
    result = box.git_get_file_diff("sample_service/app.py")
    assert result["truncated"] is False
    assert result["next_offset"] is None
    assert "0.99" in result["patch"]
    assert result["patch"].startswith(OPEN_TAG)
    assert result["status"] == "modified"


def test_diff_text_cannot_close_its_own_wrapper(box):
    result = box.git_get_file_diff("docs/notes.md")
    assert result["patch"].count(CLOSE_TAG) == 1
    assert result["patch"].endswith(CLOSE_TAG)
    assert "[/untrusted_pr_content]" in result["patch"]


def test_long_diff_is_returned_in_pages():
    box = ToolBox(make_event(patch="y" * 7000), RULES)
    first = box.git_get_file_diff("f0.py")
    assert first["truncated"] is True
    assert first["next_offset"] == MAX_DIFF_CHARS
    assert first["total_chars"] == 7000
    second = box.git_get_file_diff("f0.py", first["next_offset"])
    assert second["next_offset"] == 2 * MAX_DIFF_CHARS
    third = box.git_get_file_diff("f0.py", second["next_offset"])
    assert third["truncated"] is False
    inner = third["patch"][len(OPEN_TAG) : -len(CLOSE_TAG)]
    assert len(inner) == 1000


def test_a_file_without_a_patch_gives_an_empty_one(box):
    result = box.git_get_file_diff("assets/logo.png")
    assert result["total_chars"] == 0
    assert result["patch"] == OPEN_TAG + CLOSE_TAG


@pytest.mark.parametrize(
    "path",
    [
        "../secrets.txt",
        "/etc/passwd",
        "sample_service/../../etc/passwd",
        "sample_service/other.py",
        "",
        None,
        42,
    ],
)
def test_paths_outside_the_pull_request_are_rejected(box, path):
    result = box.git_get_file_diff(path)
    assert result["error"] == PATH_NOT_IN_PR


def test_a_path_with_dot_segments_is_normalized(box):
    result = box.git_get_file_diff("sample_service/./app.py")
    assert "error" not in result


@pytest.mark.parametrize("offset", [-1, "0", 1.5, None])
def test_bad_offsets_are_rejected(box, offset):
    assert box.git_get_file_diff("sample_service/app.py", offset)["error"] == BAD_OFFSET


def test_offset_past_the_end_gives_an_empty_page(box):
    result = box.git_get_file_diff("sample_service/app.py", 100000)
    assert result["patch"] == OPEN_TAG + CLOSE_TAG
    assert result["truncated"] is False


def test_git_tools_without_pr_data_say_so():
    box = ToolBox(None, RULES)
    assert box.git_get_pr_context()["error"] == NO_PR_CONTEXT
    assert box.git_get_file_diff("a.py")["error"] == NO_PR_CONTEXT


def test_unmonitored_table_is_not_found(box):
    result = box.db_inspect_schema("users")
    assert result["error"] == TABLE_NOT_FOUND
    assert result["monitored_tables"] == ["orders"]


def test_injection_style_table_names_are_not_found(box):
    result = box.db_inspect_schema("orders; DROP TABLE orders")
    assert result["error"] == TABLE_NOT_FOUND


def test_schema_needs_database_urls(box):
    assert box.db_inspect_schema("orders")["error"] == DB_NOT_CONFIGURED


def make_database(path, with_extra_column):
    conn = sqlite3.connect(path)
    extra = ""
    if with_extra_column:
        extra = ", discount INTEGER"
    conn.execute(
        "CREATE TABLE orders (order_id TEXT, customer_id TEXT, total INTEGER"
        + extra
        + ")"
    )
    if extra == "":
        conn.execute("INSERT INTO orders VALUES ('a', 'c1', 5)")
    else:
        conn.execute("INSERT INTO orders VALUES ('a', 'c1', 5, 0)")
    conn.commit()
    conn.close()


def test_schema_describes_both_databases_and_their_differences(tmp_path):
    make_database(tmp_path / "old.db", False)
    make_database(tmp_path / "new.db", True)
    box = ToolBox(
        load_pr_event(DATA),
        RULES,
        "sqlite:///" + str(tmp_path / "old.db"),
        "sqlite:///" + str(tmp_path / "new.db"),
    )
    result = box.db_inspect_schema("orders")
    assert result["business_key"] == ["customer_id"]
    assert result["ignore_columns"] == ["order_id"]
    assert result["old"]["row_count"] == 1
    assert result["new"]["row_count"] == 1
    assert len(result["old"]["columns"]) == 3
    assert len(result["new"]["columns"]) == 4
    assert result["column_differences"] == [
        {"column": "discount", "change": "only_in_new"}
    ]
    json.dumps(result)


def test_unreachable_database_is_reported_without_the_password():
    url = "postgresql+psycopg://app:hunter2@127.0.0.1:1/orders"
    box = ToolBox(load_pr_event(DATA), RULES, url, url)
    result = box.db_inspect_schema("orders")
    assert result["error"] == DB_UNAVAILABLE
    assert "hunter2" not in json.dumps(result)


def test_compare_columns_reports_type_changes():
    old = [{"name": "a", "type": "INTEGER"}]
    new = [{"name": "a", "type": "TEXT"}, {"name": "b", "type": "TEXT"}]
    assert compare_columns(old, new) == [
        {
            "column": "a",
            "change": "type_changed",
            "old_type": "INTEGER",
            "new_type": "TEXT",
        },
        {"column": "b", "change": "only_in_new"},
    ]


def test_wrap_neutralizes_both_tags():
    text = wrap("a " + CLOSE_TAG + " b " + OPEN_TAG)
    assert text.count(CLOSE_TAG) == 1
    assert text.count(OPEN_TAG) == 1


@pytest.mark.parametrize(
    "data",
    [
        [],
        {"title": 1, "body": "", "files": []},
        {"title": "t", "body": 5, "files": []},
        {"title": "t", "body": "", "files": "x"},
        {"title": "t", "body": "", "files": [1]},
        {"title": "t", "body": "", "files": [{"status": "added"}]},
        {"title": "t", "body": "", "files": [{"filename": "a", "patch": 3}]},
    ],
)
def test_bad_pr_data_is_rejected(data):
    with pytest.raises(PrEventError):
        read_pr_event(data)


def test_github_file_keys_are_accepted():
    event = read_pr_event(
        {
            "title": "t",
            "body": "",
            "files": [{"filename": "a/b.py", "status": "added", "patch": "p"}],
        }
    )
    assert event["files"][0]["path"] == "a/b.py"


@pytest.mark.skipif(
    "TEST_DATABASE_URL" not in os.environ,
    reason="needs TEST_DATABASE_URL",
)
def test_schema_works_on_postgres_in_a_read_only_transaction():
    from sqlalchemy import create_engine, text

    url = os.environ["TEST_DATABASE_URL"].replace(
        "postgresql://", "postgresql+psycopg://"
    )
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS orders"))
        conn.execute(text("CREATE TABLE orders (order_id TEXT, customer_id TEXT)"))
        conn.execute(text("INSERT INTO orders VALUES ('a', 'c1')"))
    box = ToolBox(load_pr_event(DATA), RULES, url, url)
    result = box.db_inspect_schema("orders")
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE orders"))
    engine.dispose()
    assert result["old"]["row_count"] == 1
    assert result["column_differences"] == []
