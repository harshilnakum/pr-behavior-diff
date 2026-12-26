import json
from types import SimpleNamespace

import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)

from pr_behavior_diff import ci
from pr_behavior_diff.telemetry import PARENT_VAR, set_tracer_override
from sample_service.app import create_app
from tests.live import LiveServer, break_refunds


def start_pair(tmp_path, broken=False):
    old_db = "sqlite:///" + str(tmp_path / "old.db")
    new_db = "sqlite:///" + str(tmp_path / "new.db")
    new_app = create_app(new_db)
    if broken:
        break_refunds(new_app)
    old = LiveServer(create_app(old_db))
    new = LiveServer(new_app)
    old.start()
    new.start()
    return old, new, old_db, new_db


@pytest.fixture
def same(tmp_path):
    old, new, old_db, new_db = start_pair(tmp_path)
    yield old, new, old_db, new_db
    old.stop()
    new.stop()


@pytest.fixture
def broken(tmp_path):
    old, new, old_db, new_db = start_pair(tmp_path, broken=True)
    yield old, new, old_db, new_db
    old.stop()
    new.stop()


def cli(tmp_path, old, new, old_db, new_db, extra=None):
    args = ["--old", old, "--new", new]
    args += ["--fixtures", "fixtures/requests.jsonl"]
    args += ["--policy", "env/policy.json", "--db-rules", "env/db_rules.json"]
    args += ["--old-db", old_db, "--new-db", new_db]
    args += ["--out-dir", str(tmp_path / "out"), "--repo", "o/r"]
    args += ["--pr", "5", "--sha", "abc123", "--health-timeout", "2"]
    return args + (extra or [])


def read_json(tmp_path, name):
    return json.loads((tmp_path / "out" / name).read_text())


def test_identical_builds_pass_with_zero_model_calls(same, tmp_path):
    old, new, old_db, new_db = same
    code = ci.main(cli(tmp_path, old.url, new.url, old_db, new_db), {})
    assert code == 0
    assert read_json(tmp_path, "report.json")["status"] == "PASSED_NO_DIFF"
    decision = read_json(tmp_path, "decision.json")
    assert decision["decision"]["verdict"] == "PASS"
    assert decision["llm_calls"] == 0


def test_a_broken_refund_fails_the_gate_without_a_model(broken, tmp_path):
    old, new, old_db, new_db = broken
    code = ci.main(cli(tmp_path, old.url, new.url, old_db, new_db), {})
    assert code == 0
    decision = read_json(tmp_path, "decision.json")
    assert decision["decision"]["verdict"] == "FAIL"
    assert decision["decision"]["agent_status"] == "NOT_CONFIGURED"


def test_without_a_token_nothing_is_posted_but_files_are_written(same, tmp_path):
    old, new, old_db, new_db = same
    ci.main(cli(tmp_path, old.url, new.url, old_db, new_db), {})
    published = tmp_path / "out" / "publish"
    assert (published / "comment.md").exists()


def test_the_verdict_is_written_to_the_output_file(same, tmp_path):
    old, new, old_db, new_db = same
    target = tmp_path / "github_output"
    environ = {"GITHUB_OUTPUT": str(target)}
    ci.main(cli(tmp_path, old.url, new.url, old_db, new_db), environ)
    assert target.read_text() == "verdict=PASS\n"


def test_a_broken_build_writes_a_fail_verdict_output(broken, tmp_path):
    old, new, old_db, new_db = broken
    target = tmp_path / "github_output"
    environ = {"GITHUB_OUTPUT": str(target)}
    ci.main(cli(tmp_path, old.url, new.url, old_db, new_db), environ)
    assert target.read_text() == "verdict=FAIL\n"


def test_an_unhealthy_environment_is_an_infra_error(same, tmp_path, capsys):
    old, new, old_db, new_db = same
    dead = "http://127.0.0.1:1"
    target = tmp_path / "github_output"
    environ = {"GITHUB_OUTPUT": str(target)}
    code = ci.main(cli(tmp_path, dead, new.url, old_db, new_db), environ)
    assert code == 1
    assert target.read_text() == "verdict=ERROR\n"
    assert not (tmp_path / "out" / "replay-results.json").exists()


def test_an_infra_error_is_still_posted_as_a_status(same, tmp_path):
    old, new, old_db, new_db = same
    dead = "http://127.0.0.1:1"
    ci.main(cli(tmp_path, dead, new.url, old_db, new_db), {})
    result = read_json(tmp_path, "publish/publish.json")
    assert result["state"] == "error"


def test_bad_fixtures_are_an_infra_error(same, tmp_path):
    old, new, old_db, new_db = same
    args = cli(tmp_path, old.url, new.url, old_db, new_db)
    args[args.index("fixtures/requests.jsonl")] = str(tmp_path / "none.jsonl")
    assert ci.main(args, {}) == 1
    assert not (tmp_path / "out" / "report.json").exists()


def test_a_bad_policy_file_is_an_infra_error(same, tmp_path):
    old, new, old_db, new_db = same
    args = cli(tmp_path, old.url, new.url, old_db, new_db)
    args[args.index("env/policy.json")] = str(tmp_path / "none.json")
    assert ci.main(args, {}) == 1


def test_one_database_url_alone_is_bad_input(tmp_path, capsys):
    args = cli(tmp_path, "http://a", "http://b", "sqlite://", "sqlite://")
    del args[args.index("--new-db") : args.index("--new-db") + 2]
    assert ci.main(args, {}) == 2
    assert "together" in capsys.readouterr().err


def test_a_missing_target_is_bad_input(tmp_path, capsys):
    args = cli(tmp_path, "http://a", "http://b", "sqlite://", "sqlite://")
    del args[args.index("--pr") : args.index("--pr") + 2]
    assert ci.main(args, {}) == 2
    assert "--pr and --sha" in capsys.readouterr().err


def write_event(tmp_path, data):
    path = tmp_path / "event.json"
    path.write_text(json.dumps(data))
    return str(path)


def test_the_event_gives_the_number_and_sha(tmp_path):
    data = {"pull_request": {"number": 9, "head": {"sha": "f00d"}}}
    assert ci.read_event(write_event(tmp_path, data)) == (9, "f00d")


@pytest.mark.parametrize(
    "data",
    [
        [],
        {},
        {"pull_request": 3},
        {"pull_request": {"number": 9}},
        {"pull_request": {"number": 9, "head": {}}},
        {"pull_request": {"number": "9", "head": {"sha": "x"}}},
        {"pull_request": {"number": 9, "head": {"sha": ""}}},
    ],
)
def test_a_bad_event_is_refused(tmp_path, data):
    with pytest.raises(ci.EventError):
        ci.read_event(write_event(tmp_path, data))


def test_a_missing_event_file_is_refused(tmp_path):
    with pytest.raises(ci.EventError):
        ci.read_event(str(tmp_path / "none.json"))


def test_the_event_path_can_come_from_the_environment(same, tmp_path):
    old, new, old_db, new_db = same
    data = {"pull_request": {"number": 9, "head": {"sha": "f00d"}}}
    environ = {"GITHUB_EVENT_PATH": write_event(tmp_path, data)}
    args = cli(tmp_path, old.url, new.url, old_db, new_db)
    del args[args.index("--pr") : args.index("--pr") + 4]
    assert ci.main(args, environ) == 0
    body = (tmp_path / "out" / "publish" / "comment.md").read_text()
    assert "f00d"[:7] in body


def test_the_pull_request_text_is_fetched_only_with_a_token(monkeypatch, tmp_path):
    calls = []

    def fake_main(argv, environ):
        calls.append(argv)
        return 0

    monkeypatch.setattr(ci.pr_context, "main", fake_main)
    args = SimpleNamespace(repo="o/r", pr_event=None)
    paths = {"context": str(tmp_path / "c.json")}
    assert ci.fetch_context(args, paths, 5, {}) is None
    assert calls == []
    path = ci.fetch_context(args, paths, 5, {"GITHUB_TOKEN": "t"})
    assert path == paths["context"]
    assert calls[0][:4] == ["--repo", "o/r", "--pr", "5"]


def test_a_failed_text_fetch_continues_without_it(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(ci.pr_context, "main", lambda argv, environ: 1)
    args = SimpleNamespace(repo="o/r", pr_event=None)
    paths = {"context": str(tmp_path / "c.json")}
    assert ci.fetch_context(args, paths, 5, {"GITHUB_TOKEN": "t"}) is None
    assert "continuing without" in capsys.readouterr().err


def test_no_repo_means_no_text_fetch(monkeypatch, tmp_path):
    monkeypatch.setattr(ci.pr_context, "main", lambda a, e: pytest.fail("called"))
    args = SimpleNamespace(repo=None, pr_event=None)
    assert ci.fetch_context(args, {}, 5, {"GITHUB_TOKEN": "t"}) is None


def test_a_given_pr_event_file_is_used_without_any_fetch(monkeypatch):
    monkeypatch.setattr(ci.pr_context, "main", lambda a, e: pytest.fail("called"))
    args = SimpleNamespace(repo="o/r", pr_event="given.json")
    assert ci.fetch_context(args, {}, 5, {"GITHUB_TOKEN": "t"}) == "given.json"


def test_the_run_span_holds_the_verdict_and_the_steps_nest_under_it(
    same, tmp_path, monkeypatch
):
    monkeypatch.delenv(PARENT_VAR, raising=False)
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    set_tracer_override(provider.get_tracer("test"))
    try:
        old, new, old_db, new_db = same
        ci.main(cli(tmp_path, old.url, new.url, old_db, new_db), {})
    finally:
        set_tracer_override(None)
    spans = {}
    for span in exporter.get_finished_spans():
        spans[span.name] = span
    root = spans["ci.run"]
    assert root.attributes["verdict"] == "PASS"
    assert root.attributes["infra_error"] is False
    for name in ["ci.provision", "ci.replay", "ci.diff", "ci.publish"]:
        assert spans[name].parent.span_id == root.context.span_id
        assert spans[name].context.trace_id == root.context.trace_id


def test_the_infra_reason_is_shown_in_the_comment(same, tmp_path):
    old, new, old_db, new_db = same
    dead = "http://127.0.0.1:1"
    ci.main(cli(tmp_path, dead, new.url, old_db, new_db), {})
    body = (tmp_path / "out" / "publish" / "comment.md").read_text()
    assert ci.ERROR_HEALTH in body


def test_the_dry_run_flag_posts_nothing_even_with_a_token(same, tmp_path):
    old, new, old_db, new_db = same
    args = cli(tmp_path, old.url, new.url, old_db, new_db, ["--dry-run"])
    assert ci.main(args, {"GITHUB_TOKEN": "t"}) == 0
    result = read_json(tmp_path, "publish/publish.json")
    assert result["status"] == "skipped"
    assert result["comment"] == "skipped"


def test_the_fetched_context_file_is_given_to_the_review(same, tmp_path, monkeypatch):
    seen = []

    def fake_review(argv):
        seen.append(argv)
        return 1

    monkeypatch.setattr(ci.review, "main", fake_review)
    monkeypatch.setattr(ci.pr_context, "main", lambda argv, environ: 0)
    old, new, old_db, new_db = same
    ci.main(cli(tmp_path, old.url, new.url, old_db, new_db), {"GITHUB_TOKEN": "t"})
    argv = seen[0]
    assert argv[argv.index("--pr-event") + 1].endswith("pr_event.json")
    assert argv[argv.index("--old-db") + 1].startswith("sqlite:")


def test_no_context_file_means_no_pr_event_argument(same, tmp_path, monkeypatch):
    seen = []

    def fake_review(argv):
        seen.append(argv)
        return 1

    monkeypatch.setattr(ci.review, "main", fake_review)
    old, new, old_db, new_db = same
    ci.main(cli(tmp_path, old.url, new.url, old_db, new_db), {})
    assert "--pr-event" not in seen[0]
