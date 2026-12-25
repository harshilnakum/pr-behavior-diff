import json

import httpx

from pr_behavior_diff.github import PAGE_SIZE, GitHubClient
from pr_behavior_diff.mcp_tools import load_pr_event
from pr_behavior_diff.pr_context import build_context, main


def file_row(name, patch="@@ -1 +1 @@\n-a\n+b\n"):
    return {
        "filename": name,
        "status": "modified",
        "additions": 1,
        "deletions": 1,
        "patch": patch,
    }


class Server:
    def __init__(self, pull=None, pages=None, fail=None):
        self.pull = pull
        if self.pull is None:
            self.pull = {"title": "Round refunds", "body": "Rounds to cents."}
        self.pages = pages
        if self.pages is None:
            self.pages = [[file_row("sample_service/app.py")]]
        self.fail = fail
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        if self.fail is not None:
            return httpx.Response(self.fail, json={"message": "nope"})
        path = request.url.path
        if path.endswith("/files"):
            page = int(request.url.params["page"])
            if page > len(self.pages):
                return httpx.Response(200, json=[])
            return httpx.Response(200, json=self.pages[page - 1])
        return httpx.Response(200, json=self.pull)


def make_client(server):
    http = httpx.Client(transport=httpx.MockTransport(server))
    return GitHubClient("tok", "o/r", http=http, sleep=lambda seconds: None)


def test_context_has_title_body_and_files():
    context = build_context(make_client(Server()), 7)
    assert context["title"] == "Round refunds"
    assert context["body"] == "Rounds to cents."
    assert context["files"][0]["path"] == "sample_service/app.py"


def test_a_missing_body_becomes_empty_text():
    server = Server(pull={"title": "t", "body": None})
    assert build_context(make_client(server), 7)["body"] == ""


def test_a_file_without_a_patch_gets_empty_text():
    row = file_row("logo.png")
    del row["patch"]
    server = Server(pages=[[row]])
    context = build_context(make_client(server), 7)
    assert context["files"][0]["patch"] == ""


def test_files_are_read_page_by_page():
    first = []
    for i in range(PAGE_SIZE):
        first.append(file_row("f" + str(i) + ".py"))
    server = Server(pages=[first, [file_row("last.py")]])
    context = build_context(make_client(server), 7)
    assert len(context["files"]) == PAGE_SIZE + 1
    assert context["files"][-1]["path"] == "last.py"


def test_reading_stops_after_three_pages():
    page = []
    for i in range(PAGE_SIZE):
        page.append(file_row("f" + str(i) + ".py"))
    server = Server(pages=[page, page, page, page, page])
    context = build_context(make_client(server), 7)
    assert len(context["files"]) == 3 * PAGE_SIZE


def test_a_short_first_page_makes_one_files_request():
    server = Server()
    build_context(make_client(server), 7)
    file_requests = 0
    for request in server.requests:
        if request.url.path.endswith("/files"):
            file_requests += 1
    assert file_requests == 1


def test_requests_use_the_pull_request_paths():
    server = Server()
    build_context(make_client(server), 7)
    paths = []
    for request in server.requests:
        paths.append(request.url.path)
    assert paths == ["/repos/o/r/pulls/7", "/repos/o/r/pulls/7/files"]


def test_main_writes_a_file_the_tool_server_can_read(tmp_path):
    out = tmp_path / "ctx" / "pr_event.json"
    code = main(
        ["--repo", "o/r", "--pr", "7", "--out", str(out)],
        environ={"GITHUB_TOKEN": "tok"},
        build_client=lambda token, repo: make_client(Server()),
    )
    assert code == 0
    assert load_pr_event(str(out))["title"] == "Round refunds"


def test_main_without_a_token_exits_two(tmp_path, capsys):
    code = main(
        ["--repo", "o/r", "--pr", "7", "--out", str(tmp_path / "x.json")],
        environ={},
    )
    assert code == 2
    assert "no token" in capsys.readouterr().err


def test_main_exits_one_when_github_refuses(tmp_path, capsys):
    out = tmp_path / "x.json"
    code = main(
        ["--repo", "o/r", "--pr", "7", "--out", str(out)],
        environ={"GITHUB_TOKEN": "tok"},
        build_client=lambda token, repo: make_client(Server(fail=403)),
    )
    assert code == 1
    assert not out.exists()
    assert "could not read the pull request" in capsys.readouterr().err


def test_the_token_never_appears_in_the_error(tmp_path, capsys):
    main(
        ["--repo", "o/r", "--pr", "7", "--out", str(tmp_path / "x.json")],
        environ={"GITHUB_TOKEN": "ghp_SECRET123"},
        build_client=lambda token, repo: make_client(Server(fail=403)),
    )
    assert "ghp_SECRET123" not in capsys.readouterr().err


def test_a_bad_title_is_reported_not_raised(tmp_path, capsys):
    server = Server(pull={"title": None, "body": ""})
    code = main(
        ["--repo", "o/r", "--pr", "7", "--out", str(tmp_path / "x.json")],
        environ={"GITHUB_TOKEN": "tok"},
        build_client=lambda token, repo: make_client(server),
    )
    assert code == 1


def test_written_json_is_plain_data(tmp_path):
    out = tmp_path / "c.json"
    main(
        ["--repo", "o/r", "--pr", "7", "--out", str(out)],
        environ={"GITHUB_TOKEN": "tok"},
        build_client=lambda token, repo: make_client(Server()),
    )
    assert json.loads(out.read_text())["files"][0]["additions"] == 1


def test_a_repo_without_a_slash_is_bad_input(tmp_path):
    code = main(
        ["--repo", "norepo", "--pr", "7", "--out", str(tmp_path / "x.json")],
        environ={"GITHUB_TOKEN": "tok"},
    )
    assert code == 2


def test_the_client_is_closed_after_success(tmp_path):
    made = []

    def build(token, repo):
        made.append(make_client(Server()))
        return made[0]

    main(
        ["--repo", "o/r", "--pr", "7", "--out", str(tmp_path / "x.json")],
        environ={"GITHUB_TOKEN": "tok"},
        build_client=build,
    )
    assert made[0].http.is_closed


def test_the_client_is_closed_after_a_failure(tmp_path):
    made = []

    def build(token, repo):
        made.append(make_client(Server(fail=500)))
        return made[0]

    main(
        ["--repo", "o/r", "--pr", "7", "--out", str(tmp_path / "x.json")],
        environ={"GITHUB_TOKEN": "tok"},
        build_client=build,
    )
    assert made[0].http.is_closed
