import json

import pytest
from pydantic import ValidationError

from pr_behavior_diff.canonical import make_rules
from pr_behavior_diff.diff import (
    diff_pairs,
    main,
    pairs_from_rows,
    path_text,
)
from pr_behavior_diff.models import DiffItem
from pr_behavior_diff.replay import HttpResult, PairResult

UUID_A = "3f2b8c1e-9a4d-4e6f-8b1a-0c2d3e4f5a6b"
UUID_B = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"


def result(body, status=200, error="", latency=1.0):
    return HttpResult("r1", "GET", "/x", status, body, latency, error)


def pair(old, new, request_id="r1", old_status=200, new_status=200):
    return PairResult(
        request_id,
        result(old, old_status),
        result(new, new_status),
    )


def one_diff(old, new, rules=None):
    items = diff_pairs([pair(old, new)], rules)
    assert len(items) == 1
    return items[0]


def test_equal_bodies_give_no_differences():
    assert diff_pairs([pair({"a": 1}, {"a": 1})]) == []


def test_no_pairs_give_no_differences():
    assert diff_pairs([]) == []


def test_changed_value_is_modified():
    item = one_diff({"status": "PAID"}, {"status": "OPEN"})
    assert item.change_type == "modified"
    assert item.target == "r1 $.status"
    assert item.old_value == "PAID"
    assert item.new_value == "OPEN"
    assert item.layer == "http"
    assert item.triggering_request_id == "r1"


def test_new_key_is_added():
    item = one_diff({"a": 1}, {"a": 1, "b": 2})
    assert item.change_type == "added"
    assert item.target == "r1 $.b"
    assert item.old_value is None
    assert item.new_value == 2


def test_missing_key_is_removed():
    item = one_diff({"a": 1, "b": 2}, {"a": 1})
    assert item.change_type == "removed"
    assert item.target == "r1 $.b"
    assert item.old_value == 2
    assert item.new_value is None


def test_nested_change_has_full_path():
    old = {"order": {"items": [{"sku": "pen"}, {"sku": "book"}]}}
    new = {"order": {"items": [{"sku": "pen"}, {"sku": "cup"}]}}
    item = one_diff(old, new)
    assert item.target == "r1 $.order.items[1].sku"


def test_status_code_change_is_status_changed():
    items = diff_pairs([pair({"a": 1}, {"a": 1}, new_status=500)])
    assert len(items) == 1
    assert items[0].change_type == "status_changed"
    assert items[0].target == "r1 http_status"
    assert items[0].old_value == 200
    assert items[0].new_value == 500


def test_status_and_body_changes_both_show_up():
    items = diff_pairs([pair({"a": 1}, {"b": 1}, new_status=500)])
    kinds = []
    for item in items:
        kinds.append(item.change_type)
    assert kinds == ["status_changed", "removed", "added"]


def test_type_change_is_modified():
    item = one_diff({"a": "1"}, {"a": 1})
    assert item.change_type == "modified"


def test_null_to_value_is_modified():
    item = one_diff({"a": None}, {"a": "x"})
    assert item.change_type == "modified"
    assert item.old_value is None


def test_true_and_one_are_different():
    item = one_diff({"a": True}, {"a": 1})
    assert item.change_type == "modified"


def test_one_and_one_point_zero_are_the_same():
    assert diff_pairs([pair({"a": 1}, {"a": 1.0})]) == []


def test_whole_body_replaced_by_text_reports_root():
    item = one_diff({"a": 1}, "oops")
    assert item.target == "r1 $"
    assert item.change_type == "modified"


def test_body_gone_reports_root():
    item = one_diff({"a": 1}, None)
    assert item.target == "r1 $"


def test_two_empty_bodies_are_equal():
    assert diff_pairs([pair(None, None)]) == []


def test_text_bodies_are_compared_after_masking():
    old = "order " + UUID_A + " missing"
    new = "order " + UUID_B + " missing"
    assert diff_pairs([pair(old, new)]) == []


def test_different_text_bodies_differ():
    item = one_diff("Not Found", "Gone")
    assert item.old_value == "Not Found"


def test_ids_and_timestamps_are_masked_before_comparing():
    old = {"order_id": UUID_A, "created_at": "2026-01-01T00:00:00.000Z"}
    new = {"order_id": UUID_B, "created_at": "2026-01-01T00:00:03.000Z"}
    assert diff_pairs([pair(old, new)]) == []


def test_ignored_path_hides_a_difference():
    rules = make_rules(ignore_json_paths=["$.trace"])
    assert diff_pairs([pair({"trace": "a"}, {"trace": "b"})], rules) == []


def test_without_the_rule_the_same_difference_shows():
    item = one_diff({"trace": "a"}, {"trace": "b"})
    assert item.target == "r1 $.trace"


def test_ordered_array_reports_changed_element_by_index():
    item = one_diff({"x": [1, 2, 3]}, {"x": [1, 9, 3]})
    assert item.target == "r1 $.x[1]"


def test_ordered_array_swap_is_two_differences():
    items = diff_pairs([pair({"x": [1, 2]}, {"x": [2, 1]})])
    assert len(items) == 2


def test_longer_array_reports_added_elements():
    items = diff_pairs([pair({"x": [1]}, {"x": [1, 2, 3]})])
    assert len(items) == 2
    assert items[0].target == "r1 $.x[1]"
    assert items[0].change_type == "added"
    assert items[1].new_value == 3


def test_shorter_array_reports_removed_elements():
    item = one_diff({"x": [1, 2]}, {"x": [1]})
    assert item.change_type == "removed"
    assert item.target == "r1 $.x[1]"
    assert item.old_value == 2


def test_unordered_array_reorder_is_no_difference():
    rules = make_rules(unordered_array_paths=["$.items"])
    old = {"items": [{"sku": "a"}, {"sku": "b"}]}
    new = {"items": [{"sku": "b"}, {"sku": "a"}]}
    assert diff_pairs([pair(old, new)], rules) == []


def test_unordered_array_with_one_new_element_has_one_difference():
    rules = make_rules(unordered_array_paths=["$.items"])
    old = {"items": ["a", "c", "d"]}
    new = {"items": ["a", "b", "c", "d"]}
    item = one_diff(old, new, rules)
    assert item.change_type == "added"
    assert item.new_value == "b"


def test_unordered_array_with_one_missing_element_has_one_difference():
    rules = make_rules(unordered_array_paths=["$.items"])
    item = one_diff({"items": ["a", "b"]}, {"items": ["a"]}, rules)
    assert item.change_type == "removed"
    assert item.old_value == "b"


def test_unordered_array_changed_element_is_removed_and_added():
    rules = make_rules(unordered_array_paths=["$.items"])
    old = {"items": [{"sku": "a", "qty": 1}]}
    new = {"items": [{"sku": "a", "qty": 2}]}
    items = diff_pairs([pair(old, new)], rules)
    kinds = []
    for item in items:
        kinds.append(item.change_type)
    assert kinds == ["removed", "added"]


def test_unordered_array_counts_duplicates():
    rules = make_rules(unordered_array_paths=["$.items"])
    item = one_diff({"items": ["a", "a"]}, {"items": ["a"]}, rules)
    assert item.change_type == "removed"


def test_unordered_array_masks_ids_inside_elements():
    rules = make_rules(unordered_array_paths=["$.items"])
    old = {"items": [{"id": UUID_A, "sku": "a"}, {"id": UUID_B, "sku": "b"}]}
    new = {"items": [{"id": UUID_B, "sku": "b"}, {"id": UUID_A, "sku": "a"}]}
    assert diff_pairs([pair(old, new)], rules) == []


def test_differences_are_numbered_across_requests():
    pairs = [
        pair({"a": 1}, {"a": 2}, request_id="r1"),
        pair({"a": 1}, {"a": 1}, request_id="r2"),
        pair({"a": 1, "b": 1}, {"a": 2, "b": 2}, request_id="r3"),
    ]
    items = diff_pairs(pairs)
    ids = []
    for item in items:
        ids.append(item.diff_id)
    assert ids == ["HTTP-001", "HTTP-002", "HTTP-003"]
    assert items[1].triggering_request_id == "r3"


def test_numbering_keeps_three_digits_up_to_a_thousand():
    pairs = []
    for i in range(1000):
        pairs.append(pair({"a": 0}, {"a": 1}, request_id="r" + str(i)))
    items = diff_pairs(pairs)
    assert items[8].diff_id == "HTTP-009"
    assert items[999].diff_id == "HTTP-1000"


def test_different_errors_are_reported():
    broken = PairResult("r1", result(None), result(None, 0, "timeout"))
    items = diff_pairs([broken])
    targets = []
    for item in items:
        targets.append(item.target)
    assert targets == ["r1 http_status", "r1 error"]
    assert items[1].new_value == "timeout"


def test_same_error_on_both_sides_is_not_a_difference():
    both = PairResult("r1", result(None, 0, "down"), result(None, 0, "down"))
    assert diff_pairs([both]) == []


def test_latency_is_not_a_behavior_difference():
    slow = PairResult("r1", result({"a": 1}), result({"a": 1}, latency=900.0))
    assert diff_pairs([slow]) == []


def test_path_text_for_keys_and_indexes():
    assert path_text([]) == "$"
    assert path_text(["a", 0, "b"]) == "$.a[0].b"


def test_diff_item_rejects_unknown_change_type():
    with pytest.raises(ValidationError):
        DiffItem(
            diff_id="HTTP-001",
            layer="http",
            target="t",
            change_type="renamed",
            triggering_request_id="r1",
        )


def test_diff_item_rejects_unknown_layer():
    with pytest.raises(ValidationError):
        DiffItem(
            diff_id="HTTP-001",
            layer="redis",
            target="t",
            change_type="added",
            triggering_request_id="r1",
        )


def write_rows(path, pairs):
    rows = []
    for item in pairs:
        rows.append(
            {
                "request_id": item.request_id,
                "old": item.old.__dict__,
                "new": item.new.__dict__,
            }
        )
    path.write_text(json.dumps(rows))


def test_pairs_round_trip_through_rows(tmp_path):
    original = [pair({"a": 1}, {"a": 2})]
    path = tmp_path / "pairs.json"
    write_rows(path, original)
    rows = json.loads(path.read_text())
    assert pairs_from_rows(rows) == original


def test_cli_prints_counts_and_writes_items(tmp_path, capsys):
    path = tmp_path / "pairs.json"
    out = tmp_path / "diff.json"
    write_rows(path, [pair({"a": 1}, {"a": 2}), pair({"a": 1}, {"a": 1})])
    code = main(["--pairs", str(path), "--out", str(out)])
    assert code == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary == {"requests": 2, "differences": 1}
    rows = json.loads(out.read_text())
    assert rows[0]["diff_id"] == "HTTP-001"
    assert rows[0]["change_type"] == "modified"


def test_cli_uses_a_rules_file(tmp_path, capsys):
    path = tmp_path / "pairs.json"
    rules = tmp_path / "rules.json"
    write_rows(path, [pair({"a": 1}, {"a": 2})])
    rules.write_text(json.dumps({"ignore_json_paths": ["$.a"]}))
    code = main(["--pairs", str(path), "--rules", str(rules)])
    assert code == 0
    assert json.loads(capsys.readouterr().out)["differences"] == 0


def test_cli_exits_two_for_a_missing_file(tmp_path):
    assert main(["--pairs", str(tmp_path / "none.json")]) == 2


def test_cli_exits_two_for_bad_rules(tmp_path):
    path = tmp_path / "pairs.json"
    rules = tmp_path / "rules.json"
    write_rows(path, [])
    rules.write_text(json.dumps({"nope": 1}))
    assert main(["--pairs", str(path), "--rules", str(rules)]) == 2
