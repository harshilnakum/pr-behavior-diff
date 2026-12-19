import pytest

from pr_behavior_diff.canonical import (
    RulesError,
    canonical_text,
    canonicalize,
    make_rules,
    rules_from_config,
)

UUID_A = "3f2b8c1e-9a4d-4e6f-8b1a-0c2d3e4f5a6b"
UUID_B = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"


def test_uuid_is_masked_in_a_value():
    rules = make_rules()
    assert canonicalize({"id": UUID_A}, rules) == {"id": "<uuid>"}


def test_two_different_uuids_become_equal():
    rules = make_rules()
    one = canonicalize({"id": UUID_A}, rules)
    two = canonicalize({"id": UUID_B}, rules)
    assert one == two


def test_uuid_inside_text_is_masked():
    rules = make_rules()
    text = "/orders/" + UUID_A + "/pay"
    assert canonicalize(text, rules) == "/orders/<uuid>/pay"


def test_uppercase_uuid_is_masked():
    rules = make_rules()
    assert canonicalize(UUID_A.upper(), rules) == "<uuid>"


def test_iso_timestamp_with_z_is_masked():
    rules = make_rules()
    value = canonicalize("2026-01-01T00:00:08.000Z", rules)
    assert value == "<iso8601>"


def test_iso_timestamp_with_offset_is_masked():
    rules = make_rules()
    assert canonicalize("2026-01-01T10:00:00+05:30", rules) == "<iso8601>"
    assert canonicalize("2026-01-01 10:00:00", rules) == "<iso8601>"


def test_plain_date_is_not_masked():
    rules = make_rules()
    assert canonicalize("2026-01-01", rules) == "2026-01-01"


def test_text_around_a_timestamp_stays():
    rules = make_rules()
    value = canonicalize("paid at 2026-01-01T00:00:02Z ok", rules)
    assert value == "paid at <iso8601> ok"


def test_custom_masks_replace_the_defaults():
    rules = make_rules(mask_regex={"digits": r"\d+"})
    assert canonicalize("order 42", rules) == "order <digits>"
    assert canonicalize("abc", rules) == "abc"


def test_empty_mask_table_turns_masking_off():
    rules = make_rules(mask_regex={})
    assert canonicalize(UUID_A, rules) == UUID_A


def test_bad_mask_regex_is_rejected():
    with pytest.raises(RulesError):
        make_rules(mask_regex={"broken": "("})


def test_ignored_key_is_removed():
    rules = make_rules(ignore_json_paths=["$.created_at"])
    value = canonicalize({"created_at": "x", "status": "PAID"}, rules)
    assert value == {"status": "PAID"}


def test_ignored_nested_key_is_removed():
    rules = make_rules(ignore_json_paths=["$.order.trace"])
    body = {"order": {"trace": "t", "id": 1}}
    assert canonicalize(body, rules) == {"order": {"id": 1}}


def test_wildcard_ignores_a_key_in_every_element():
    rules = make_rules(ignore_json_paths=["$.items[*].line_id"])
    body = {"items": [{"line_id": 1, "sku": "a"}, {"line_id": 2, "sku": "b"}]}
    value = canonicalize(body, rules)
    assert value == {"items": [{"sku": "a"}, {"sku": "b"}]}


def test_ignored_path_leaves_same_name_elsewhere():
    rules = make_rules(ignore_json_paths=["$.a"])
    value = canonicalize({"a": 1, "b": {"a": 2}}, rules)
    assert value == {"b": {"a": 2}}


def test_unordered_array_is_sorted():
    rules = make_rules(unordered_array_paths=["$.items"])
    one = canonicalize({"items": [{"sku": "b"}, {"sku": "a"}]}, rules)
    two = canonicalize({"items": [{"sku": "a"}, {"sku": "b"}]}, rules)
    assert one == two


def test_ordered_array_keeps_its_order():
    rules = make_rules()
    value = canonicalize({"items": ["b", "a"]}, rules)
    assert value == {"items": ["b", "a"]}


def test_unordered_numbers_are_sorted_as_text():
    rules = make_rules(unordered_array_paths=["$.ids"])
    value = canonicalize({"ids": [3, 1, 2]}, rules)
    assert value == {"ids": [1, 2, 3]}


def test_unordered_pattern_with_wildcard_reaches_inner_arrays():
    rules = make_rules(unordered_array_paths=["$.orders[*].tags"])
    body = {"orders": [{"tags": ["y", "x"]}, {"tags": ["b", "a"]}]}
    value = canonicalize(body, rules)
    assert value == {"orders": [{"tags": ["x", "y"]}, {"tags": ["a", "b"]}]}


def test_masks_apply_before_sorting():
    rules = make_rules(unordered_array_paths=["$.ids"])
    one = canonicalize({"ids": [UUID_A, "z"]}, rules)
    two = canonicalize({"ids": ["z", UUID_B]}, rules)
    assert one == two


def test_whole_numbers_given_as_floats_become_ints():
    rules = make_rules()
    assert canonicalize({"n": 2.0, "m": 2.5}, rules) == {"n": 2, "m": 2.5}


def test_booleans_stay_booleans():
    rules = make_rules()
    value = canonicalize({"ok": True}, rules)
    assert value["ok"] is True


def test_none_and_plain_text_bodies_work():
    rules = make_rules()
    assert canonicalize(None, rules) is None
    assert canonicalize("Not Found", rules) == "Not Found"


def test_input_is_not_changed():
    rules = make_rules(ignore_json_paths=["$.a"], unordered_array_paths=["$.b"])
    body = {"a": 1, "b": [2, 1]}
    canonicalize(body, rules)
    assert body == {"a": 1, "b": [2, 1]}


def test_canonical_text_ignores_key_order():
    assert canonical_text({"a": 1, "b": 2}) == canonical_text({"b": 2, "a": 1})


def test_bad_path_in_rules_is_rejected():
    with pytest.raises(RulesError):
        make_rules(ignore_json_paths=["items"])


def test_config_with_unknown_key_is_rejected():
    with pytest.raises(RulesError):
        rules_from_config({"ignore_paths": []})


def test_config_must_be_a_mapping():
    with pytest.raises(RulesError):
        rules_from_config(["x"])


def test_missing_config_gives_default_masks():
    rules = rules_from_config(None)
    assert canonicalize(UUID_A, rules) == "<uuid>"


def test_config_values_are_used():
    config = {
        "ignore_json_paths": ["$.created_at"],
        "unordered_array_paths": ["$.items"],
    }
    rules = rules_from_config(config)
    body = {"created_at": "t", "items": [2, 1]}
    assert canonicalize(body, rules) == {"items": [1, 2]}
