import pytest

from pr_behavior_diff.template import MissingVariable, fill, find_names


def test_text_without_names_is_unchanged():
    assert fill("/orders", {}) == "/orders"


def test_name_is_replaced():
    assert fill("/orders/{order_id}", {"order_id": "a1"}) == "/orders/a1"


def test_two_names_in_one_string():
    text = fill("{a}-{b}", {"a": "x", "b": "y"})
    assert text == "x-y"


def test_numbers_become_text():
    assert fill("id{n}", {"n": 7}) == "id7"


def test_nested_structures_are_filled():
    value = {"ids": ["{a}", {"inner": "{b}"}], "count": 3}
    result = fill(value, {"a": "x", "b": "y"})
    assert result == {"ids": ["x", {"inner": "y"}], "count": 3}


def test_original_value_is_not_changed():
    value = {"id": "{a}"}
    fill(value, {"a": "x"})
    assert value == {"id": "{a}"}


def test_dict_keys_are_not_filled():
    assert fill({"{a}": 1}, {"a": "x"}) == {"{a}": 1}


def test_missing_name_raises_with_the_name():
    with pytest.raises(MissingVariable) as caught:
        fill("/orders/{order_id}", {})
    assert str(caught.value) == "'order_id'"


def test_find_names_in_nested_values():
    value = {"a": "{x}", "b": ["{y} and {z}", 5, None]}
    assert sorted(find_names(value)) == ["x", "y", "z"]


def test_find_names_ignores_non_names():
    assert find_names("{} { a } {1a} plain") == []
