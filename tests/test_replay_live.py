import json
import socket
import threading
import time

import pytest
import uvicorn

from pr_behavior_diff.fixtures import load_fixtures
from pr_behavior_diff.replay import main, replay_pair, summarize
from sample_service.app import create_app


class LiveServer:
    def __init__(self, app):
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        config = uvicorn.Config(app, log_level="error")
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(
            target=self.server.run, kwargs={"sockets": [self.sock]}, daemon=True
        )

    def start(self):
        self.thread.start()
        deadline = time.monotonic() + 10
        while not self.server.started:
            if time.monotonic() > deadline:
                raise RuntimeError("server did not start")
            time.sleep(0.02)

    def stop(self):
        self.server.should_exit = True
        self.thread.join(timeout=10)
        self.sock.close()

    @property
    def url(self):
        return "http://127.0.0.1:" + str(self.port)


def break_refunds(app):
    @app.middleware("http")
    async def fail_refunds(request, call_next):
        response = await call_next(request)
        if request.url.path.endswith("/refund") and response.status_code == 200:
            from starlette.responses import JSONResponse

            return JSONResponse({"detail": "refund disabled"}, status_code=500)
        return response


@pytest.fixture
def pair(tmp_path):
    old_app = create_app("sqlite:///" + str(tmp_path / "old.db"))
    new_app = create_app("sqlite:///" + str(tmp_path / "new.db"))
    old = LiveServer(old_app)
    new = LiveServer(new_app)
    old.start()
    new.start()
    yield old, new, new_app
    old.stop()
    new.stop()


@pytest.fixture
def broken_pair(tmp_path):
    old_app = create_app("sqlite:///" + str(tmp_path / "old.db"))
    new_app = create_app("sqlite:///" + str(tmp_path / "new.db"))
    break_refunds(new_app)
    old = LiveServer(old_app)
    new = LiveServer(new_app)
    old.start()
    new.start()
    yield old, new
    old.stop()
    new.stop()


def test_same_code_gives_same_statuses(pair):
    old, new, _ = pair
    fixtures = load_fixtures("fixtures/requests.jsonl")
    pairs = replay_pair(old.url, new.url, fixtures)
    assert summarize(pairs) == {
        "requests": 13,
        "status_differences": 0,
        "errors": 0,
    }


def test_expected_statuses_for_the_shipped_fixtures(pair):
    old, new, _ = pair
    fixtures = load_fixtures("fixtures/requests.jsonl")
    pairs = replay_pair(old.url, new.url, fixtures)
    statuses = {}
    for item in pairs:
        statuses[item.request_id] = item.old.status
    assert statuses["r01_create_order"] == 201
    assert statuses["r03_pay"] == 200
    assert statuses["r05_refund"] == 200
    assert statuses["r07_refund_again"] == 409
    assert statuses["r10_pay_cancelled"] == 409
    assert statuses["r11_get_missing"] == 404
    assert statuses["r12_bad_body"] == 422
    assert statuses["r13_health"] == 200


def test_ids_differ_but_timestamps_match(pair):
    old, new, _ = pair
    fixtures = load_fixtures("fixtures/requests.jsonl")
    pairs = replay_pair(old.url, new.url, fixtures)
    first = pairs[0]
    assert first.old.body["order_id"] != first.new.body["order_id"]
    assert first.old.body["created_at"] == first.new.body["created_at"]
    assert first.old.body["created_at"] == "2026-01-01T00:00:00.000Z"
    paid = pairs[2]
    assert paid.old.body["updated_at"] == "2026-01-01T00:00:02.000Z"
    refunded = pairs[4]
    assert refunded.old.body["updated_at"] == "2026-01-01T00:00:08.000Z"
    assert refunded.old.body["updated_at"] == refunded.new.body["updated_at"]


def test_replay_is_repeatable_across_runs(tmp_path):
    fixtures = load_fixtures("fixtures/requests.jsonl")
    stamps = []
    for name in ("one", "two"):
        app = create_app("sqlite:///" + str(tmp_path / (name + ".db")))
        server = LiveServer(app)
        server.start()
        pairs = replay_pair(server.url, server.url, fixtures[:1])
        server.stop()
        stamps.append(pairs[0].old.body["created_at"])
    assert stamps[0] == stamps[1]


def test_broken_refund_shows_up_as_status_difference(broken_pair):
    old, new = broken_pair
    fixtures = load_fixtures("fixtures/requests.jsonl")
    pairs = replay_pair(old.url, new.url, fixtures)
    different = []
    for item in pairs:
        if item.old.status != item.new.status:
            different.append(item.request_id)
    assert "r05_refund" in different
    assert summarize(pairs)["errors"] == 0


def test_server_down_is_recorded_not_raised(pair):
    old, new, _ = pair
    fixtures = load_fixtures("fixtures/requests.jsonl")[:2]
    dead = "http://127.0.0.1:1"
    pairs = replay_pair(old.url, dead, fixtures)
    assert pairs[0].new.status == 0
    assert pairs[0].new.error != ""
    assert pairs[0].old.status == 201


def test_cli_writes_results_file(pair, tmp_path, capsys):
    old, new, _ = pair
    out = tmp_path / "results.json"
    code = main(
        [
            "--old",
            old.url + "/",
            "--new",
            new.url,
            "--fixtures",
            "fixtures/requests.jsonl",
            "--out",
            str(out),
        ]
    )
    assert code == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["requests"] == 13
    rows = json.loads(out.read_text())
    assert len(rows) == 13
    assert rows[0]["old"]["status"] == 201


def test_cli_exits_one_when_a_server_is_down(pair, tmp_path):
    old, _, _ = pair
    code = main(
        [
            "--old",
            old.url,
            "--new",
            "http://127.0.0.1:1",
            "--fixtures",
            "fixtures/requests.jsonl",
        ]
    )
    assert code == 1
