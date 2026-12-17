import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from pr_behavior_diff.health import (
    HealthTimeout,
    fetch_status,
    main,
    wait_for_all,
    wait_for_health,
)


class FakeClock:
    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


def scripted_fetch(results):
    calls = []

    def fetch(url):
        calls.append(url)
        result = results[min(len(calls), len(results)) - 1]
        if isinstance(result, Exception):
            raise result
        return result

    fetch.calls = calls
    return fetch


def test_returns_at_once_when_healthy():
    timer = FakeClock()
    fetch = scripted_fetch([200])
    wait_for_health(
        "http://x/health",
        fetch=fetch,
        sleep=timer.sleep,
        clock=timer.clock,
    )
    assert len(fetch.calls) == 1
    assert timer.sleeps == []


def test_retries_until_service_comes_up():
    timer = FakeClock()
    fetch = scripted_fetch([ConnectionRefusedError("no"), 503, 200])
    wait_for_health(
        "http://x/health",
        timeout=10,
        interval=2,
        fetch=fetch,
        sleep=timer.sleep,
        clock=timer.clock,
    )
    assert len(fetch.calls) == 3
    assert timer.sleeps == [2, 2]


def test_times_out_with_last_reason():
    timer = FakeClock()
    fetch = scripted_fetch([503])
    with pytest.raises(HealthTimeout) as caught:
        wait_for_health(
            "http://x/health",
            timeout=5,
            interval=2,
            fetch=fetch,
            sleep=timer.sleep,
            clock=timer.clock,
        )
    assert "status 503" in str(caught.value)
    assert "http://x/health" in str(caught.value)
    assert len(fetch.calls) == 4


def test_timeout_reports_connection_error():
    timer = FakeClock()
    fetch = scripted_fetch([ConnectionRefusedError("refused")])
    with pytest.raises(HealthTimeout) as caught:
        wait_for_health(
            "http://x/health",
            timeout=1,
            interval=1,
            fetch=fetch,
            sleep=timer.sleep,
            clock=timer.clock,
        )
    assert "ConnectionRefusedError" in str(caught.value)


def test_zero_timeout_still_tries_once():
    timer = FakeClock()
    fetch = scripted_fetch([200])
    wait_for_health(
        "http://x/health",
        timeout=0,
        fetch=fetch,
        sleep=timer.sleep,
        clock=timer.clock,
    )
    assert len(fetch.calls) == 1


def test_wait_for_all_checks_every_url():
    timer = FakeClock()
    fetch = scripted_fetch([200])
    wait_for_all(
        ["http://a/health", "http://b/health"],
        fetch=fetch,
        sleep=timer.sleep,
        clock=timer.clock,
    )
    assert fetch.calls == ["http://a/health", "http://b/health"]


def test_wait_for_all_fails_on_the_unhealthy_one():
    timer = FakeClock()
    fetch = scripted_fetch([200, 500])
    with pytest.raises(HealthTimeout) as caught:
        wait_for_all(
            ["http://a/health", "http://b/health"],
            timeout=1,
            interval=1,
            fetch=fetch,
            sleep=timer.sleep,
            clock=timer.clock,
        )
    assert "http://b/health" in str(caught.value)


class StatusHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        code = 200
        if self.path == "/down":
            code = 503
        self.send_response(code)
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, format, *args):
        pass


@pytest.fixture
def server_url():
    server = HTTPServer(("127.0.0.1", 0), StatusHandler)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    yield "http://127.0.0.1:" + str(server.server_port)
    server.shutdown()
    server.server_close()
    thread.join()


def test_fetch_status_reads_real_responses(server_url):
    assert fetch_status(server_url + "/health") == 200
    assert fetch_status(server_url + "/down") == 503


def test_wait_for_health_against_a_real_server(server_url):
    wait_for_health(server_url + "/health", timeout=5, interval=0.1)
    with pytest.raises(HealthTimeout):
        wait_for_health(server_url + "/down", timeout=0.3, interval=0.1)


def test_main_returns_zero_when_healthy(server_url):
    url = server_url + "/health"
    assert main(["--timeout", "5", url]) == 0


def test_main_returns_one_and_reports_when_unhealthy(server_url, capsys):
    url = server_url + "/down"
    code = main(["--timeout", "0.3", "--interval", "0.1", url])
    assert code == 1
    assert "not healthy" in capsys.readouterr().err
