import json

import httpx
import pytest

from pr_behavior_diff.github import (
    BOT_LOGIN,
    MARKER,
    GitHubClient,
    GitHubError,
)


class Server:
    def __init__(self, replies):
        self.replies = list(replies)
        self.seen = []

    def __call__(self, request):
        body = None
        if request.content:
            body = json.loads(request.content)
        self.seen.append(
            (request.method, request.url.path, dict(request.url.params), body)
        )
        item = self.replies.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def reply(code, data=None, headers=None):
    return httpx.Response(code, json=data, headers=headers)


def make_client(server, sleeps=None, tries=3):
    http = httpx.Client(transport=httpx.MockTransport(server))
    pauses = sleeps
    if pauses is None:
        pauses = []
    return GitHubClient(
        "tok-123", "acme/orders", http=http, sleep=pauses.append, max_tries=tries
    )


def comment(comment_id, body, login=BOT_LOGIN):
    return {"id": comment_id, "body": body, "user": {"login": login}}


def test_missing_token_or_bad_repo_is_rejected():
    with pytest.raises(GitHubError):
        GitHubClient("", "acme/orders")
    with pytest.raises(GitHubError):
        GitHubClient(None, "acme/orders")
    with pytest.raises(GitHubError):
        GitHubClient("tok", "orders")
    with pytest.raises(GitHubError):
        GitHubClient("tok", "a/b/c")


def test_requests_carry_the_token_and_api_version():
    seen = []

    def handler(request):
        seen.append(request.headers)
        return reply(200, [])

    http = httpx.Client(transport=httpx.MockTransport(handler))
    client = GitHubClient("tok-123", "acme/orders", http=http)
    client.find_comment(7)
    assert seen[0]["authorization"] == "Bearer tok-123"
    assert seen[0]["x-github-api-version"] == "2022-11-28"


def test_find_comment_matches_marker_and_author():
    items = [
        comment(1, "hello"),
        comment(2, MARKER + " forged", login="mallory"),
        comment(3, MARKER + " real"),
    ]
    client = make_client(Server([reply(200, items)]))
    assert client.find_comment(7) == 3


def test_find_comment_without_an_author_filter_takes_any_author():
    items = [comment(2, MARKER, login="someone")]
    client = make_client(Server([reply(200, items)]))
    assert client.find_comment(7, author=None) == 2


def test_find_comment_returns_none_when_missing():
    client = make_client(Server([reply(200, [comment(1, "hi")])]))
    assert client.find_comment(7) is None


def test_find_comment_ignores_a_null_body():
    items = [{"id": 1, "body": None, "user": {"login": BOT_LOGIN}}]
    client = make_client(Server([reply(200, items)]))
    assert client.find_comment(7) is None


def test_find_comment_reads_the_next_page():
    first = []
    for number in range(100):
        first.append(comment(number + 1, "x"))
    second = [comment(500, MARKER)]
    server = Server([reply(200, first), reply(200, second)])
    client = make_client(server)
    assert client.find_comment(7) == 500
    assert server.seen[0][2]["page"] == "1"
    assert server.seen[1][2]["page"] == "2"


def test_find_comment_stops_after_the_page_limit():
    full = []
    for number in range(100):
        full.append(comment(number + 1, "x"))
    pages = []
    for _ in range(10):
        pages.append(reply(200, full))
    server = Server(pages)
    client = make_client(server)
    assert client.find_comment(7) is None
    assert len(server.seen) == 10


def test_upsert_creates_when_nothing_exists():
    server = Server([reply(200, []), reply(201, {"id": 42})])
    client = make_client(server)
    action, comment_id = client.upsert_comment(7, MARKER + " body")
    assert (action, comment_id) == ("created", 42)
    method, path, _, body = server.seen[1]
    assert method == "POST"
    assert path == "/repos/acme/orders/issues/7/comments"
    assert body == {"body": MARKER + " body"}


def test_upsert_updates_the_existing_comment():
    server = Server([reply(200, [comment(9, MARKER)]), reply(200, {"id": 9})])
    client = make_client(server)
    action, comment_id = client.upsert_comment(7, MARKER + " new")
    assert (action, comment_id) == ("updated", 9)
    method, path, _, body = server.seen[1]
    assert method == "PATCH"
    assert path == "/repos/acme/orders/issues/comments/9"
    assert body == {"body": MARKER + " new"}


def test_set_status_sends_state_context_and_a_cut_description():
    server = Server([reply(201, {"id": 1})])
    client = make_client(server)
    client.set_status("abc123", "failure", "x" * 300, "https://ci/run/1")
    method, path, _, body = server.seen[0]
    assert method == "POST"
    assert path == "/repos/acme/orders/statuses/abc123"
    assert body["state"] == "failure"
    assert body["context"] == "behavior-diff"
    assert len(body["description"]) == 140
    assert body["target_url"] == "https://ci/run/1"


def test_set_status_leaves_out_an_empty_target_url():
    server = Server([reply(201, {"id": 1})])
    client = make_client(server)
    client.set_status("abc123", "success", "fine")
    assert "target_url" not in server.seen[0][3]


def test_server_errors_are_retried_with_growing_waits():
    sleeps = []
    server = Server([reply(502), reply(503), reply(200, [])])
    client = make_client(server, sleeps)
    assert client.find_comment(7) is None
    assert len(server.seen) == 3
    assert sleeps == [1, 2]


def test_retry_after_is_honoured_and_capped():
    sleeps = []
    server = Server(
        [
            reply(429, headers={"retry-after": "5"}),
            reply(429, headers={"retry-after": "500"}),
            reply(200, []),
        ]
    )
    client = make_client(server, sleeps)
    client.find_comment(7)
    assert sleeps == [5, 30]


def test_gives_up_after_the_last_try():
    sleeps = []
    server = Server([reply(500), reply(500), reply(500)])
    client = make_client(server, sleeps)
    with pytest.raises(GitHubError) as caught:
        client.find_comment(7)
    assert caught.value.code == 500
    assert len(server.seen) == 3
    assert len(sleeps) == 2


def test_network_errors_are_retried_and_then_reported():
    boom = httpx.ConnectError("down")
    server = Server([boom, boom])
    client = make_client(server, tries=2)
    with pytest.raises(GitHubError) as caught:
        client.find_comment(7)
    assert "ConnectError" in str(caught.value)
    assert caught.value.code is None


def test_client_errors_are_not_retried():
    sleeps = []
    server = Server([reply(403, {"message": "Resource not accessible"})])
    client = make_client(server, sleeps)
    with pytest.raises(GitHubError) as caught:
        client.set_status("abc", "success", "ok")
    assert caught.value.code == 403
    assert "Resource not accessible" in str(caught.value)
    assert len(server.seen) == 1
    assert sleeps == []


def test_errors_never_contain_the_token():
    server = Server([reply(401, {"message": "Bad credentials"})])
    client = make_client(server)
    with pytest.raises(GitHubError) as caught:
        client.set_status("abc", "success", "ok")
    assert "tok-123" not in str(caught.value)


def test_a_non_json_error_body_still_gives_a_clean_error():
    server = Server([httpx.Response(404, text="nope")])
    client = make_client(server)
    with pytest.raises(GitHubError) as caught:
        client.set_status("abc", "success", "ok")
    assert "404" in str(caught.value)
