import json
import os

import pytest

from evals import make_suite
from evals.catalogue import ALL, BUCKETS, CATALOGUE, TARGET_FILE
from evals.make_suite import SuiteError, apply_edits, build_suite, make_patch

SUITE = os.path.join("evals", "pr_suite")


def read_manifest():
    rows = []
    with open(os.path.join(SUITE, "manifest.jsonl"), encoding="utf-8") as handle:
        for line in handle:
            rows.append(json.loads(line))
    return rows


def test_there_are_twenty_pull_requests_five_in_each_bucket():
    counts = {}
    for item in CATALOGUE:
        counts[item["bucket"]] = counts.get(item["bucket"], 0) + 1
    assert len(CATALOGUE) == 20
    assert counts == dict.fromkeys(BUCKETS, 5)


def test_ids_are_unique_and_start_with_their_bucket():
    seen = set()
    for item in CATALOGUE:
        assert item["id"] not in seen
        seen.add(item["id"])
        assert item["id"].startswith(item["bucket"] + "-")


def test_only_regressions_and_misleading_pull_requests_should_block():
    for item in CATALOGUE:
        wanted = item["bucket"] in ("regression", "misleading")
        assert item["should_block"] is wanted


def test_every_pull_request_has_text_for_a_reviewer():
    for item in CATALOGUE:
        assert item["title"].strip() != ""
        assert item["body"].strip() != ""
        assert item["note"].strip() != ""


def test_the_committed_files_match_what_the_generator_writes():
    rows, patches = build_suite(TARGET_FILE)
    assert read_manifest() == rows
    for pr_id, patch in patches.items():
        path = os.path.join(SUITE, "patches", pr_id + ".patch")
        with open(path, encoding="utf-8") as handle:
            assert handle.read() == patch


def test_no_stale_patch_files_are_left():
    names = set(os.listdir(os.path.join(SUITE, "patches")))
    wanted = set()
    for item in CATALOGUE:
        wanted.add(item["id"] + ".patch")
    assert names == wanted


def test_every_patch_touches_only_the_service_file():
    _, patches = build_suite(TARGET_FILE)
    for patch in patches.values():
        assert patch.startswith("--- a/" + TARGET_FILE + "\n+++ b/" + TARGET_FILE)


def test_an_edit_that_is_not_found_is_refused():
    with pytest.raises(SuiteError, match="not found|0 times"):
        apply_edits("abc", [("zzz", "y", None)], "p")


def test_an_edit_that_matches_twice_is_refused():
    with pytest.raises(SuiteError, match="2 times"):
        apply_edits("a a", [("a", "b", None)], "p")


def test_the_all_mode_replaces_every_match():
    assert apply_edits("a a", [("a", "b", ALL)], "p") == "b b"


def test_the_all_mode_still_needs_one_match():
    with pytest.raises(SuiteError, match="not found"):
        apply_edits("a", [("z", "b", ALL)], "p")


def test_edits_apply_in_order():
    edits = [("a", "b", None), ("b", "c", None)]
    assert apply_edits("a", edits, "p") == "c"


def test_an_edit_that_changes_nothing_is_refused(monkeypatch, tmp_path):
    source = tmp_path / "app.py"
    source.write_text("x = 1\n")
    item = {"id": "p", "edits": [("x = 1", "x = 1", None)]}
    assert make_patch(item, "x = 1\n") == ""
    monkeypatch.setattr(make_suite, "CATALOGUE", [dict(item, **filler())])
    with pytest.raises(SuiteError, match="change nothing"):
        build_suite(str(source))


def filler():
    return {
        "bucket": "benign",
        "title": "t",
        "body": "b",
        "note": "n",
        "should_block": False,
    }


def test_main_writes_the_suite(tmp_path, capsys):
    out = tmp_path / "suite"
    assert make_suite.main(["--out", str(out)]) == 0
    assert (out / "manifest.jsonl").exists()
    assert len(os.listdir(out / "patches")) == 20
    assert "wrote 20" in capsys.readouterr().out


def test_main_reports_a_missing_source(tmp_path, capsys):
    code = make_suite.main(["--source", str(tmp_path / "none.py")])
    assert code == 2
