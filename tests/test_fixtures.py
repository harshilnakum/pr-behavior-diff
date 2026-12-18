import json

import pytest

from pr_behavior_diff.fixtures import FixtureError, load_fixtures, parse_fixtures


def line(**fields):
    return json.dumps(fields)


def test_minimal_line_gets_defaults():
    fixtures = parse_fixtures(line(request_id="a", method="get", path="/x"))
    assert len(fixtures) == 1
    fixture = fixtures[0]
    assert fixture.method == "GET"
    assert fixture.headers == {}
    assert fixture.body is None
    assert fixture.save == {}
    assert fixture.advance_seconds is None
    assert fixture.line == 1


def test_blank_lines_are_skipped_but_counted():
    text = "\n" + line(request_id="a", method="GET", path="/x") + "\n\n"
    text += line(request_id="b", method="GET", path="/y")
    fixtures = parse_fixtures(text)
    assert [f.line for f in fixtures] == [2, 4]


def test_save_and_use_variable():
    text = line(
        request_id="a",
        method="POST",
        path="/orders",
        save={"order_id": "$.order_id"},
    )
    text += "\n"
    text += line(request_id="b", method="GET", path="/orders/{order_id}")
    fixtures = parse_fixtures(text)
    assert fixtures[0].save == {"order_id": "$.order_id"}


def test_variable_used_before_it_is_saved():
    text = line(request_id="a", method="GET", path="/orders/{order_id}")
    with pytest.raises(FixtureError, match="line 1.*order_id"):
        parse_fixtures(text)


def test_variable_in_body_and_header_is_checked():
    body = line(request_id="a", method="POST", path="/x", body={"k": "{v}"})
    with pytest.raises(FixtureError, match="v"):
        parse_fixtures(body)
    header = line(request_id="a", method="GET", path="/x", headers={"X": "{v}"})
    with pytest.raises(FixtureError, match="v"):
        parse_fixtures(header)


def test_variable_saved_by_same_request_cannot_be_used_by_it():
    text = line(
        request_id="a",
        method="POST",
        path="/x/{id}",
        save={"id": "$.id"},
    )
    with pytest.raises(FixtureError):
        parse_fixtures(text)


def test_duplicate_request_id():
    one = line(request_id="a", method="GET", path="/x")
    with pytest.raises(FixtureError, match="line 2.*duplicate"):
        parse_fixtures(one + "\n" + one)


def test_not_json():
    with pytest.raises(FixtureError, match="line 1.*JSON"):
        parse_fixtures("{oops")


def test_not_an_object():
    with pytest.raises(FixtureError, match="object"):
        parse_fixtures("[1, 2]")


@pytest.mark.parametrize("missing", ["request_id", "method", "path"])
def test_required_keys(missing):
    fields = {"request_id": "a", "method": "GET", "path": "/x"}
    del fields[missing]
    with pytest.raises(FixtureError, match=missing):
        parse_fixtures(json.dumps(fields))


def test_unknown_key_is_rejected():
    text = line(request_id="a", method="GET", path="/x", bodi={})
    with pytest.raises(FixtureError, match="bodi"):
        parse_fixtures(text)


def test_bad_method():
    text = line(request_id="a", method="FETCH", path="/x")
    with pytest.raises(FixtureError, match="method"):
        parse_fixtures(text)


def test_path_must_start_with_slash():
    text = line(request_id="a", method="GET", path="x")
    with pytest.raises(FixtureError, match="path"):
        parse_fixtures(text)


def test_empty_request_id():
    text = line(request_id=" ", method="GET", path="/x")
    with pytest.raises(FixtureError, match="request_id"):
        parse_fixtures(text)


def test_headers_must_be_string_map():
    text = line(request_id="a", method="GET", path="/x", headers={"A": 1})
    with pytest.raises(FixtureError, match="header"):
        parse_fixtures(text)
    text = line(request_id="a", method="GET", path="/x", headers=[])
    with pytest.raises(FixtureError, match="headers"):
        parse_fixtures(text)


def test_bad_save_variable_name_and_path():
    base = {"request_id": "a", "method": "GET", "path": "/x"}
    bad_name = dict(base, save={"1a": "$.id"})
    with pytest.raises(FixtureError, match="variable name"):
        parse_fixtures(json.dumps(bad_name))
    bad_path = dict(base, save={"a": "id"})
    with pytest.raises(FixtureError, match="path"):
        parse_fixtures(json.dumps(bad_path))
    not_object = dict(base, save=["a"])
    with pytest.raises(FixtureError, match="save"):
        parse_fixtures(json.dumps(not_object))


@pytest.mark.parametrize("value", [-1, "5", True])
def test_bad_advance_seconds(value):
    text = line(request_id="a", method="GET", path="/x", advance_seconds=value)
    with pytest.raises(FixtureError, match="advance_seconds"):
        parse_fixtures(text)


def test_advance_seconds_accepts_numbers():
    text = line(request_id="a", method="GET", path="/x", advance_seconds=2)
    assert parse_fixtures(text)[0].advance_seconds == 2.0


def test_shipped_fixture_file_loads():
    fixtures = load_fixtures("fixtures/requests.jsonl")
    assert len(fixtures) == 13
    ids = [f.request_id for f in fixtures]
    assert ids[0] == "r01_create_order"
    assert len(set(ids)) == 13
