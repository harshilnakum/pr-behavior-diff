import pytest

from pr_behavior_diff.jsonpath import (
    PathError,
    extract,
    matches,
    parse_path,
    parse_pattern,
)


def test_root_returns_everything():
    assert extract({"a": 1}, "$") == {"a": 1}


def test_key_lookup():
    assert extract({"order_id": "x1"}, "$.order_id") == "x1"


def test_nested_keys():
    data = {"a": {"b": {"c": 5}}}
    assert extract(data, "$.a.b.c") == 5


def test_list_index():
    assert extract({"items": [10, 20, 30]}, "$.items[1]") == 20


def test_key_inside_list_item():
    data = {"payments": [{"id": "p1"}, {"id": "p2"}]}
    assert extract(data, "$.payments[1].id") == "p2"


def test_index_on_top_level_list():
    assert extract([[1, 2], [3]], "$[1][0]") == 3


def test_falsy_values_are_returned():
    assert extract({"n": 0}, "$.n") == 0
    assert extract({"n": None}, "$.n") is None


def test_missing_key_raises():
    with pytest.raises(PathError):
        extract({"a": 1}, "$.b")


def test_index_out_of_range_raises():
    with pytest.raises(PathError):
        extract({"a": [1]}, "$.a[3]")


def test_key_on_a_list_raises():
    with pytest.raises(PathError):
        extract([1, 2], "$.a")


def test_index_on_a_dict_raises():
    with pytest.raises(PathError):
        extract({"a": 1}, "$[0]")


def test_path_must_start_with_dollar():
    with pytest.raises(PathError):
        parse_path("order_id")


def test_bad_syntax_raises():
    for path in ("$..a", "$.a b", "$[x]", "$.", "$.1a"):
        with pytest.raises(PathError):
            parse_path(path)


def test_non_string_path_raises():
    with pytest.raises(PathError):
        parse_path(None)


def test_parse_pattern_accepts_wildcard():
    assert parse_pattern("$.items[*].id") == ["items", "*", "id"]


def test_parse_path_rejects_wildcard():
    with pytest.raises(PathError):
        parse_path("$.items[*]")


def test_matches_wildcard_only_against_indexes():
    pattern = parse_pattern("$.items[*].id")
    assert matches(pattern, ["items", 3, "id"])
    assert not matches(pattern, ["items", "x", "id"])


def test_matches_needs_same_length():
    pattern = parse_pattern("$.items")
    assert not matches(pattern, ["items", 0])
    assert not matches(pattern, [])


def test_matches_plain_keys_exactly():
    assert matches(parse_pattern("$.a.b"), ["a", "b"])
    assert not matches(parse_pattern("$.a.b"), ["a", "c"])
