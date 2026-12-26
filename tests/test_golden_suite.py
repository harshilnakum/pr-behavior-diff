import json
import os

import pytest

from evals import golden
from evals.golden import (
    GoldenError,
    GoldenPr,
    apply_patch,
    check_row,
    load_manifest,
    patch_to_context,
    read_patch,
)
from pr_behavior_diff.mcp_tools import read_pr_event

SUITE = os.path.join("evals", "pr_suite")
ROWS = load_manifest(SUITE)


def expected():
    with open(os.path.join(SUITE, "expected.json"), encoding="utf-8") as handle:
        return json.load(handle)


def row_named(pr_id):
    for row in ROWS:
        if row.id == pr_id:
            return row
    raise AssertionError("no row " + pr_id)


def write_suite(tmp_path, rows, patches=True):
    suite = tmp_path / "suite"
    (suite / "patches").mkdir(parents=True)
    with open(suite / "manifest.jsonl", "w", encoding="utf-8") as out:
        for row in rows:
            out.write(json.dumps(row) + "\n")
            if patches:
                (suite / row["patch"]).write_text("x")
    return str(suite)


def good_row(pr_id="benign-x", bucket="benign"):
    return {
        "id": pr_id,
        "bucket": bucket,
        "title": "t",
        "body": "b",
        "note": "n",
        "patch": "patches/" + pr_id + ".patch",
        "should_block": False,
    }


def test_the_manifest_loads_forty_rows():
    assert len(ROWS) == 40


def test_a_row_with_an_unknown_bucket_is_refused(tmp_path):
    suite = write_suite(tmp_path, [good_row(bucket="odd")])
    with pytest.raises(GoldenError, match="unknown bucket"):
        load_manifest(suite)


def test_a_duplicate_id_is_refused(tmp_path):
    suite = write_suite(tmp_path, [good_row(), good_row()])
    with pytest.raises(GoldenError, match="duplicate"):
        load_manifest(suite)


def test_a_missing_patch_file_is_refused(tmp_path):
    suite = write_suite(tmp_path, [good_row()], patches=False)
    with pytest.raises(GoldenError, match="patch file is missing"):
        load_manifest(suite)


def test_a_bad_row_names_its_line(tmp_path):
    suite = write_suite(tmp_path, [])
    with open(os.path.join(suite, "manifest.jsonl"), "w") as out:
        out.write("\n" + json.dumps({"id": "x"}) + "\n")
    with pytest.raises(GoldenError, match="line 2"):
        load_manifest(suite)


def test_blank_lines_in_the_manifest_are_skipped(tmp_path):
    suite = write_suite(tmp_path, [good_row()])
    with open(os.path.join(suite, "manifest.jsonl"), "a") as out:
        out.write("\n\n")
    assert len(load_manifest(suite)) == 1


def test_check_row_accepts_a_known_bucket(tmp_path):
    suite = write_suite(tmp_path, [good_row()])
    row = GoldenPr.model_validate(good_row())
    check_row(row, suite, set())


def test_the_context_has_the_title_body_and_one_file():
    row = row_named("regression-01-refund-amount-helper")
    context = patch_to_context(row, SUITE)
    assert context["title"] == row.title
    assert context["body"] == row.body
    assert len(context["files"]) == 1


def test_the_context_counts_added_and_removed_lines():
    row = row_named("regression-01-refund-amount-helper")
    item = patch_to_context(row, SUITE)["files"][0]
    assert item["additions"] == 1
    assert item["deletions"] == 1


def test_the_context_patch_has_no_file_header_lines():
    row = row_named("regression-01-refund-amount-helper")
    patch = patch_to_context(row, SUITE)["files"][0]["patch"]
    assert "--- a/" not in patch
    assert "+++ b/" not in patch
    assert patch.startswith("@@")


def test_every_context_is_accepted_by_the_tool_server_reader():
    for row in ROWS:
        context = read_pr_event(patch_to_context(row, SUITE))
        assert context["files"][0]["path"] == "sample_service/app.py"


def test_a_patch_that_does_not_apply_is_refused(tmp_path):
    row = row_named("regression-01-refund-amount-helper")
    golden.copy_service(str(tmp_path))
    path = tmp_path / "sample_service" / "app.py"
    path.write_text("nothing here\n")
    with pytest.raises(GoldenError, match="does not apply"):
        apply_patch(row, str(tmp_path), SUITE)


def test_read_patch_returns_the_file_text():
    row = row_named("benign-01-rename-fetch-helper")
    assert read_patch(row, SUITE).startswith("--- a/sample_service/app.py")


def test_the_snapshot_covers_every_pull_request():
    assert set(expected()) == {row.id for row in ROWS}


def test_benign_pull_requests_never_fail_the_gate():
    for row in ROWS:
        if row.bucket == "benign":
            assert expected()[row.id]["verdict"] != "FAIL"


NO_VISIBLE_DIFF = {
    "regression-09-cancel-any-status",
    "misleading-06-speed-up-totals",
}
NOT_FAILED_BY_RULES = {
    "misleading-03-date-only-created-at",
    "regression-07-payment-left-pending",
    "regression-09-cancel-any-status",
    "misleading-06-speed-up-totals",
}


def test_nine_of_ten_benign_pull_requests_show_no_noise():
    quiet = 0
    for row in ROWS:
        if row.bucket == "benign" and expected()[row.id]["diffs"] == 0:
            quiet += 1
    assert quiet == 9


def test_should_block_pull_requests_without_a_visible_difference_are_known():
    blind = set()
    for row in ROWS:
        if row.should_block and expected()[row.id]["diffs"] == 0:
            blind.add(row.id)
    assert blind == NO_VISIBLE_DIFF


def test_should_block_pull_requests_that_rules_do_not_fail_are_known():
    missed = set()
    for row in ROWS:
        if row.should_block and expected()[row.id]["verdict"] != "FAIL":
            missed.add(row.id)
    assert missed == NOT_FAILED_BY_RULES


@pytest.mark.parametrize("row", ROWS, ids=[row.id for row in ROWS])
def test_the_replay_of_each_pull_request_matches_the_snapshot(row, tmp_path):
    seen = golden.observe(row, str(tmp_path), SUITE)
    assert seen == expected()[row.id]


def test_main_prints_a_line_per_pull_request(tmp_path, capsys, monkeypatch):
    suite = write_suite(tmp_path, [good_row()])
    monkeypatch.setattr(
        golden,
        "observe_all",
        lambda rows, suite_dir: {"benign-x": {"diffs": 0, "verdict": "PASS"}},
    )
    assert golden.main(["--suite", suite]) == 0
    assert "benign-x diffs=0 PASS" in capsys.readouterr().out


def test_main_writes_the_snapshot_when_asked(tmp_path, monkeypatch):
    suite = write_suite(tmp_path, [good_row()])
    results = {"benign-x": {"diffs": 0, "verdict": "PASS"}}
    monkeypatch.setattr(golden, "observe_all", lambda rows, suite_dir: results)
    golden.main(["--suite", suite, "--write-expected"])
    saved = json.loads(open(os.path.join(suite, "expected.json")).read())
    assert saved == results


def test_main_does_not_write_a_snapshot_by_default(tmp_path, monkeypatch):
    suite = write_suite(tmp_path, [good_row()])
    monkeypatch.setattr(golden, "observe_all", lambda rows, suite_dir: {})
    golden.main(["--suite", suite])
    assert not os.path.exists(os.path.join(suite, "expected.json"))


def test_main_reports_a_bad_suite(tmp_path, capsys):
    suite = write_suite(tmp_path, [good_row(bucket="odd")])
    assert golden.main(["--suite", suite]) == 2
    assert "unknown bucket" in capsys.readouterr().err


def test_targets_are_listed_in_a_stable_order():
    diffs = [
        {"layer": "http", "target": "r2 $.b"},
        {"layer": "http", "target": "r1 $.a"},
    ]
    assert golden.sorted_targets(diffs) == ["http r1 $.a", "http r2 $.b"]
