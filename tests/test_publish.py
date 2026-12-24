import json

import httpx

from pr_behavior_diff.github import MARKER, GitHubClient
from pr_behavior_diff.policy import Decision, ItemDecision
from pr_behavior_diff.publish import main
from pr_behavior_diff.review import main as review_main
from test_review import cli_args, money_diff, write_report

SHA = "0123456789abcdef"


def write_decision(tmp_path, verdict="FAIL"):
    item = ItemDecision(
        diff_id="HTTP-001",
        severity="FAIL",
        label="UNINTENDED",
        rule_id="http-status",
        reason="status changed",
        escalated=False,
        note="",
    )
    decision = Decision(
        verdict=verdict,
        next_state="PUBLISHING",
        agent_status="DONE",
        items=[item],
    )
    path = tmp_path / "decision.json"
    path.write_text(json.dumps({"decision": decision.model_dump(), "llm_calls": 2}))
    return str(path)


class Recorder:
    def __init__(self, fail_on=None):
        self.calls = []
        self.fail_on = fail_on

    def __call__(self, request):
        body = None
        if request.content:
            body = json.loads(request.content)
        self.calls.append((request.method, request.url.path, body))
        for part in self.fail_on or []:
            if part in request.url.path:
                return httpx.Response(403, json={"message": "no access"})
        if request.method == "GET":
            return httpx.Response(200, json=[])
        return httpx.Response(201, json={"id": 77})


def builder(recorder):
    def build(repo, token, dry_run):
        if dry_run:
            return None
        http = httpx.Client(transport=httpx.MockTransport(recorder))
        return GitHubClient(token, repo, http=http, sleep=lambda seconds: None)

    return build


def run(tmp_path, recorder, extra=None, decision=None, env=None):
    path = decision
    if path is None:
        path = write_decision(tmp_path)
    args = [
        "--decision",
        path,
        "--repo",
        "acme/orders",
        "--pr",
        "7",
        "--sha",
        SHA,
        "--out-dir",
        str(tmp_path / "out"),
    ]
    args.extend(extra or [])
    environ = env
    if environ is None:
        environ = {"GITHUB_TOKEN": "tok"}
    return main(args, environ, builder(recorder))


def saved(tmp_path):
    with open(tmp_path / "out" / "publish.json", encoding="utf-8") as handle:
        return json.load(handle)


def test_status_then_comment_are_sent(tmp_path, capsys):
    recorder = Recorder()
    code = run(tmp_path, recorder)
    assert code == 0
    methods = []
    for call in recorder.calls:
        methods.append((call[0], call[1]))
    assert methods[0] == ("POST", "/repos/acme/orders/statuses/" + SHA)
    assert methods[1] == ("GET", "/repos/acme/orders/issues/7/comments")
    assert methods[2] == ("POST", "/repos/acme/orders/issues/7/comments")
    assert recorder.calls[0][2]["state"] == "failure"
    assert recorder.calls[2][2]["body"].startswith(MARKER)
    assert "status set, comment created 77" in capsys.readouterr().out


def test_files_are_written(tmp_path):
    run(tmp_path, Recorder())
    comment = (tmp_path / "out" / "comment.md").read_text()
    assert comment.startswith(MARKER)
    assert saved(tmp_path)["state"] == "failure"
    assert saved(tmp_path)["comment"] == "created 77"


def test_no_token_is_a_dry_run_that_still_writes_files(tmp_path, capsys):
    recorder = Recorder()
    code = run(tmp_path, recorder, env={})
    assert code == 0
    assert recorder.calls == []
    assert saved(tmp_path)["status"] == "skipped"
    assert (tmp_path / "out" / "comment.md").exists()
    assert "no GITHUB_TOKEN" in capsys.readouterr().err


def test_dry_run_flag_posts_nothing_even_with_a_token(tmp_path, capsys):
    recorder = Recorder()
    code = run(tmp_path, recorder, extra=["--dry-run"])
    assert code == 0
    assert recorder.calls == []
    assert "no GITHUB_TOKEN" not in capsys.readouterr().err


def test_comment_failure_alone_keeps_exit_zero(tmp_path):
    recorder = Recorder(fail_on=["/issues/"])
    code = run(tmp_path, recorder)
    assert code == 0
    assert saved(tmp_path)["status"] == "set"
    assert saved(tmp_path)["comment"].startswith("failed")


def test_status_failure_gives_exit_one_but_still_tries_the_comment(tmp_path):
    recorder = Recorder(fail_on=["/statuses/"])
    code = run(tmp_path, recorder)
    assert code == 1
    assert saved(tmp_path)["status"].startswith("failed")
    assert saved(tmp_path)["comment"] == "created 77"


def test_unreadable_decision_sets_an_error_status_and_fails_the_job(tmp_path):
    recorder = Recorder()
    code = run(tmp_path, recorder, decision=str(tmp_path / "missing.json"))
    assert code == 1
    assert recorder.calls[0][2]["state"] == "error"
    assert "no result" in recorder.calls[2][2]["body"]


def test_bad_json_in_the_decision_file_is_an_error_too(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text("{not json")
    recorder = Recorder()
    code = run(tmp_path, recorder, decision=str(path))
    assert code == 1
    assert recorder.calls[0][2]["state"] == "error"


def test_explicit_error_skips_reading_the_decision(tmp_path):
    recorder = Recorder()
    code = run(tmp_path, recorder, extra=["--error", "replay timed out"])
    assert code == 1
    assert recorder.calls[0][2]["state"] == "error"
    assert "replay timed out" in recorder.calls[2][2]["body"]


def test_a_bad_repo_name_exits_with_two(tmp_path):
    args = [
        "--decision",
        write_decision(tmp_path),
        "--repo",
        "orders",
        "--pr",
        "7",
        "--sha",
        SHA,
        "--out-dir",
        str(tmp_path / "out"),
    ]
    code = main(args, {"GITHUB_TOKEN": "tok"})
    assert code == 2


def test_job_summary_gets_the_comment(tmp_path):
    summary = tmp_path / "summary.md"
    summary.write_text("earlier\n")
    run(tmp_path, Recorder(), extra=["--summary-file", str(summary)])
    text = summary.read_text()
    assert text.startswith("earlier\n")
    assert MARKER in text


def test_job_summary_is_written_even_in_a_dry_run(tmp_path):
    summary = tmp_path / "summary.md"
    run(tmp_path, Recorder(), extra=["--summary-file", str(summary)], env={})
    assert MARKER in summary.read_text()


def test_an_unwritable_summary_file_does_not_fail_the_run(tmp_path, capsys):
    bad = str(tmp_path / "no_dir" / "summary.md")
    code = run(tmp_path, Recorder(), extra=["--summary-file", bad])
    assert code == 0
    assert "could not write the job summary" in capsys.readouterr().err


def test_pass_verdict_sends_success(tmp_path):
    recorder = Recorder()
    path = write_decision(tmp_path, "PASS")
    run(tmp_path, recorder, decision=path)
    assert recorder.calls[0][2]["state"] == "success"


def test_run_url_goes_to_the_status_and_the_comment(tmp_path):
    recorder = Recorder()
    run(tmp_path, recorder, extra=["--run-url", "https://ci.example/run/5"])
    assert recorder.calls[0][2]["target_url"] == "https://ci.example/run/5"
    assert "https://ci.example/run/5" in recorder.calls[2][2]["body"]


def test_the_token_never_reaches_the_output_files(tmp_path):
    run(tmp_path, Recorder(fail_on=["/statuses/"]))
    for name in ("comment.md", "publish.json"):
        assert "tok" not in (tmp_path / "out" / name).read_text().replace("token", "")


def test_review_without_a_model_flows_into_the_comment(tmp_path):
    report = write_report(tmp_path / "report.json", money_diff())
    code = review_main(cli_args(report, tmp_path / "review"), build_chat=lambda: None)
    assert code == 0
    recorder = Recorder()
    decision = str(tmp_path / "review" / "decision.json")
    assert run(tmp_path, recorder, decision=decision) == 0
    assert recorder.calls[0][2]["state"] == "failure"
    assert recorder.calls[0][2]["description"].endswith("(rules only)")
    body = recorder.calls[2][2]["body"]
    assert "## Behavior diff: FAIL" in body
    assert "did not finish (NOT_CONFIGURED)" in body
    assert "PG-001" in body
