import json

import pytest

from pr_behavior_diff.canonical import make_rules
from pr_behavior_diff.diff import diff_pairs, main
from pr_behavior_diff.fixtures import load_fixtures
from pr_behavior_diff.replay import main as replay_main
from pr_behavior_diff.replay import replay_pair
from sample_service.app import create_app
from tests.live import LiveServer, break_refunds


def start_pair(tmp_path, break_new=False):
    old_app = create_app("sqlite:///" + str(tmp_path / "old.db"))
    new_app = create_app("sqlite:///" + str(tmp_path / "new.db"))
    if break_new:
        break_refunds(new_app)
    old = LiveServer(old_app)
    new = LiveServer(new_app)
    old.start()
    new.start()
    return old, new


@pytest.fixture
def same_pair(tmp_path):
    old, new = start_pair(tmp_path)
    yield old, new
    old.stop()
    new.stop()


@pytest.fixture
def broken_pair(tmp_path):
    old, new = start_pair(tmp_path, break_new=True)
    yield old, new
    old.stop()
    new.stop()


def test_same_code_gives_zero_differences(same_pair):
    old, new = same_pair
    fixtures = load_fixtures("fixtures/requests.jsonl")
    pairs = replay_pair(old.url, new.url, fixtures)
    assert diff_pairs(pairs) == []


def test_raw_bodies_differ_so_the_masks_are_doing_work(same_pair):
    old, new = same_pair
    fixtures = load_fixtures("fixtures/requests.jsonl")
    pairs = replay_pair(old.url, new.url, fixtures)
    assert pairs[0].old.body != pairs[0].new.body
    no_masks = make_rules(mask_regex={})
    assert len(diff_pairs(pairs, no_masks)) > 0


def test_broken_refund_is_reported_on_the_refund_requests(broken_pair):
    old, new = broken_pair
    fixtures = load_fixtures("fixtures/requests.jsonl")
    pairs = replay_pair(old.url, new.url, fixtures)
    items = diff_pairs(pairs)
    changed = []
    for item in items:
        if item.change_type == "status_changed":
            changed.append(item.triggering_request_id)
    assert "r05_refund" in changed
    assert len(items) > 0


def test_cli_chain_from_replay_file_to_zero_differences(same_pair, tmp_path, capsys):
    old, new = same_pair
    results = tmp_path / "results.json"
    replay_code = replay_main(
        [
            "--old",
            old.url,
            "--new",
            new.url,
            "--fixtures",
            "fixtures/requests.jsonl",
            "--out",
            str(results),
        ]
    )
    capsys.readouterr()
    assert replay_code == 0
    code = main(["--pairs", str(results)])
    assert code == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary == {"requests": 13, "differences": 0}
