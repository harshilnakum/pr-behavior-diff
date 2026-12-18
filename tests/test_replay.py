import json

from pr_behavior_diff.fixtures import Fixture, parse_fixtures
from pr_behavior_diff.replay import (
    TIMESTAMP_HEADER,
    http_send,
    main,
    parse_body,
    replay_environment,
    replay_pair,
    summarize,
)


class FakeServer:
    def __init__(self, replies=None):
        self.calls = []
        self.replies = replies or {}

    def send(self, method, url, headers, data, timeout):
        self.calls.append(
            {
                "method": method,
                "url": url,
                "headers": dict(headers),
                "data": data,
                "timeout": timeout,
            }
        )
        key = method + " " + url
        reply = self.replies.get(key, (200, '{"ok": true}'))
        if isinstance(reply, Exception):
            raise reply
        return reply


def make_fixture(request_id, method="GET", path="/x", **fields):
    return Fixture(request_id=request_id, method=method, path=path, **fields)


def test_each_request_is_sent_with_a_virtual_timestamp():
    server = FakeServer()
    fixtures = [make_fixture("a"), make_fixture("b"), make_fixture("c")]
    replay_environment("http://h", fixtures, send=server.send)
    stamps = []
    for call in server.calls:
        stamps.append(call["headers"][TIMESTAMP_HEADER])
    assert stamps == [
        "2026-01-01T00:00:00.000Z",
        "2026-01-01T00:00:01.000Z",
        "2026-01-01T00:00:02.000Z",
    ]


def test_advance_seconds_moves_the_clock_after_the_request():
    server = FakeServer()
    fixtures = [make_fixture("a", advance_seconds=30), make_fixture("b")]
    replay_environment("http://h", fixtures, send=server.send)
    second = server.calls[1]["headers"][TIMESTAMP_HEADER]
    assert second == "2026-01-01T00:00:30.000Z"


def test_custom_start_is_used():
    server = FakeServer()
    replay_environment(
        "http://h",
        [make_fixture("a")],
        start="2030-02-03T04:05:06Z",
        send=server.send,
    )
    stamp = server.calls[0]["headers"][TIMESTAMP_HEADER]
    assert stamp == "2030-02-03T04:05:06.000Z"


def test_body_is_sent_as_json():
    server = FakeServer()
    fixture = make_fixture("a", "POST", "/orders", body={"k": [1, 2]})
    replay_environment("http://h", [fixture], send=server.send)
    call = server.calls[0]
    assert json.loads(call["data"]) == {"k": [1, 2]}
    assert call["headers"]["Content-Type"] == "application/json"
    assert call["url"] == "http://h/orders"


def test_request_without_body_sends_no_data():
    server = FakeServer()
    replay_environment("http://h", [make_fixture("a")], send=server.send)
    assert server.calls[0]["data"] is None
    assert "Content-Type" not in server.calls[0]["headers"]


def test_fixture_headers_are_kept():
    server = FakeServer()
    fixture = make_fixture("a", headers={"X-Role": "admin"})
    replay_environment("http://h", [fixture], send=server.send)
    assert server.calls[0]["headers"]["X-Role"] == "admin"


def test_timeout_is_passed_in_seconds():
    server = FakeServer()
    replay_environment(
        "http://h", [make_fixture("a")], timeout_ms=2500, send=server.send
    )
    assert server.calls[0]["timeout"] == 2.5


def test_response_is_recorded():
    server = FakeServer({"GET http://h/x": (404, '{"detail": "no"}')})
    results = replay_environment("http://h", [make_fixture("a")], send=server.send)
    assert results[0].status == 404
    assert results[0].body == {"detail": "no"}
    assert results[0].error == ""
    assert results[0].request_id == "a"


def test_latency_comes_from_the_timer():
    ticks = iter([10.0, 10.25])
    server = FakeServer()
    results = replay_environment(
        "http://h",
        [make_fixture("a")],
        send=server.send,
        timer=lambda: next(ticks),
    )
    assert results[0].latency_ms == 250.0


def test_saved_value_is_used_in_later_path_and_body():
    server = FakeServer({"POST http://h/orders": (201, '{"order_id": "o9"}')})
    fixtures = [
        make_fixture("a", "POST", "/orders", save={"order_id": "$.order_id"}),
        make_fixture("b", "GET", "/orders/{order_id}"),
        make_fixture("c", "POST", "/log", body={"ref": "{order_id}"}),
    ]
    results = replay_environment("http://h", fixtures, send=server.send)
    assert server.calls[1]["url"] == "http://h/orders/o9"
    assert json.loads(server.calls[2]["data"]) == {"ref": "o9"}
    assert results[1].path == "/orders/o9"


def test_each_environment_keeps_its_own_values():
    old = FakeServer({"POST http://old/orders": (201, '{"order_id": "OLD"}')})
    new = FakeServer({"POST http://new/orders": (201, '{"order_id": "NEW"}')})

    def send(method, url, headers, data, timeout):
        if url.startswith("http://old"):
            return old.send(method, url, headers, data, timeout)
        return new.send(method, url, headers, data, timeout)

    fixtures = [
        make_fixture("a", "POST", "/orders", save={"id": "$.order_id"}),
        make_fixture("b", "GET", "/orders/{id}"),
    ]
    pairs = replay_pair("http://old", "http://new", fixtures, send=send)
    assert pairs[1].old.path == "/orders/OLD"
    assert pairs[1].new.path == "/orders/NEW"


def test_pairs_follow_fixture_order():
    server = FakeServer()
    fixtures = [make_fixture("a"), make_fixture("b")]
    pairs = replay_pair("http://o", "http://n", fixtures, send=server.send)
    assert [p.request_id for p in pairs] == ["a", "b"]
    assert pairs[0].old.request_id == "a"
    assert len(server.calls) == 4


def test_old_and_new_get_the_same_timestamps():
    server = FakeServer()
    fixtures = [make_fixture("a", advance_seconds=7), make_fixture("b")]
    replay_pair("http://o", "http://n", fixtures, send=server.send)
    stamps = []
    for call in server.calls:
        stamps.append(call["headers"][TIMESTAMP_HEADER])
    assert stamps[0:2] == stamps[2:4]


def test_connection_error_is_recorded_and_replay_continues():
    server = FakeServer({"GET http://h/a": ConnectionRefusedError("down")})
    fixtures = [make_fixture("a", path="/a"), make_fixture("b", path="/b")]
    results = replay_environment("http://h", fixtures, send=server.send)
    assert results[0].status == 0
    assert "ConnectionRefusedError" in results[0].error
    assert results[1].status == 200


def test_timeout_is_recorded_as_error():
    server = FakeServer({"GET http://h/x": TimeoutError("slow")})
    results = replay_environment("http://h", [make_fixture("a")], send=server.send)
    assert results[0].status == 0
    assert "TimeoutError" in results[0].error


def test_missing_variable_is_an_error_and_nothing_is_sent():
    server = FakeServer()
    fixtures = [make_fixture("a", path="/orders/{order_id}")]
    results = replay_environment("http://h", fixtures, send=server.send)
    assert server.calls == []
    assert results[0].error == "missing variable 'order_id'"
    assert results[0].status == 0


def test_failed_save_is_an_error_and_later_use_fails():
    server = FakeServer({"POST http://h/orders": (500, '{"detail": "boom"}')})
    fixtures = [
        make_fixture("a", "POST", "/orders", save={"id": "$.order_id"}),
        make_fixture("b", "GET", "/orders/{id}"),
    ]
    results = replay_environment("http://h", fixtures, send=server.send)
    assert results[0].status == 500
    assert "cannot save id" in results[0].error
    assert "missing variable" in results[1].error


def test_error_response_does_not_stop_replay():
    server = FakeServer({"GET http://h/a": (500, "oops")})
    fixtures = [make_fixture("a", path="/a"), make_fixture("b", path="/b")]
    results = replay_environment("http://h", fixtures, send=server.send)
    assert results[0].status == 500
    assert results[0].body == "oops"
    assert results[1].status == 200


def test_parse_body_cases():
    assert parse_body("") is None
    assert parse_body('{"a": 1}') == {"a": 1}
    assert parse_body("plain text") == "plain text"


def test_summary_counts_differences_and_errors():
    server = FakeServer({"GET http://n/b": (500, "x")})
    server.replies["GET http://o/c"] = ConnectionError("down")
    fixtures = [
        make_fixture("a", path="/a"),
        make_fixture("b", path="/b"),
        make_fixture("c", path="/c"),
    ]
    pairs = replay_pair("http://o", "http://n", fixtures, send=server.send)
    summary = summarize(pairs)
    assert summary == {
        "requests": 3,
        "status_differences": 2,
        "errors": 1,
    }


def test_http_send_to_nothing_raises_os_error():
    try:
        http_send("GET", "http://127.0.0.1:1/x", {}, None, 0.5)
    except OSError:
        return
    raise AssertionError("expected an OSError")


def test_cli_reports_bad_fixture_file(tmp_path, capsys):
    path = tmp_path / "bad.jsonl"
    path.write_text("{oops")
    code = main(["--old", "http://o", "--new", "http://n", "--fixtures", str(path)])
    assert code == 2
    assert "line 1" in capsys.readouterr().err


def test_cli_reports_missing_fixture_file(tmp_path, capsys):
    missing = str(tmp_path / "none.jsonl")
    code = main(["--old", "http://o", "--new", "http://n", "--fixtures", missing])
    assert code == 2


def test_parse_fixtures_feeds_replay():
    text = '{"request_id": "a", "method": "GET", "path": "/x"}'
    server = FakeServer()
    results = replay_environment("http://h", parse_fixtures(text), send=server.send)
    assert results[0].status == 200
