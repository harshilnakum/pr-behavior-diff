import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from sample_service.app import create_app
from tests.live import LiveServer, break_refunds

ROOT = Path(__file__).parent.parent


def load_yaml(name):
    return yaml.safe_load((ROOT / name).read_text())


def action_steps():
    return load_yaml("action.yml")["runs"]["steps"]


def step_named(name):
    for step in action_steps():
        if step.get("name") == name:
            return step
    raise AssertionError("no step named " + name)


def test_the_action_is_a_composite_action():
    assert load_yaml("action.yml")["runs"]["using"] == "composite"


def test_both_build_urls_are_required():
    inputs = load_yaml("action.yml")["inputs"]
    assert inputs["old-url"]["required"] is True
    assert inputs["new-url"]["required"] is True


def test_the_other_inputs_have_defaults():
    inputs = load_yaml("action.yml")["inputs"]
    for name, spec in inputs.items():
        if name in ("old-url", "new-url"):
            continue
        assert spec["required"] is False
        assert "default" in spec


def test_the_token_defaults_to_the_job_token():
    inputs = load_yaml("action.yml")["inputs"]
    assert inputs["github-token"]["default"] == "${{ github.token }}"


def test_the_verdict_output_comes_from_the_gate_step():
    output = load_yaml("action.yml")["outputs"]["verdict"]
    assert output["value"] == "${{ steps.gate.outputs.verdict }}"


def test_no_input_is_pasted_into_a_shell_script():
    for step in action_steps():
        assert "${{" not in step.get("run", "")


def test_every_script_step_names_its_shell():
    for step in action_steps():
        if "run" in step:
            assert step["shell"] == "bash"


def test_every_uv_run_is_locked():
    for step in action_steps():
        for line in step.get("run", "").splitlines():
            if "uv run" in line:
                assert "--locked" in line


def test_secrets_are_only_given_to_the_gate_step():
    text = (ROOT / "action.yml").read_text()
    assert text.count("inputs.github-token") == 1
    assert text.count("inputs.llm-api-key") == 1
    env = step_named("Run the gate")["env"]
    assert env["GITHUB_TOKEN"] == "${{ inputs.github-token }}"
    assert env["LLM_API_KEY"] == "${{ inputs.llm-api-key }}"


def test_the_trace_starts_before_the_gate():
    names = []
    for step in action_steps():
        names.append(step.get("name"))
    assert names.index("Start a trace") < names.index("Run the gate")


def workflow():
    return load_yaml(".github/workflows/behavior-diff.yml")


def test_the_workflow_runs_on_pull_requests_only():
    triggers = workflow()[True]
    assert list(triggers) == ["pull_request"]


def test_the_workflow_asks_for_the_least_permissions():
    assert workflow()["permissions"] == {
        "contents": "read",
        "pull-requests": "write",
        "statuses": "write",
    }


def test_the_workflow_skips_pull_requests_from_forks():
    job = workflow()["jobs"]["gate"]
    assert "head.repo.full_name == github.repository" in job["if"]


def test_the_workflow_uses_the_action_from_this_checkout():
    uses = []
    for step in workflow()["jobs"]["gate"]["steps"]:
        uses.append(step.get("uses"))
    assert "./" in uses


def test_the_workflow_builds_the_old_side_from_the_base_commit():
    steps = workflow()["jobs"]["gate"]["steps"]
    base = steps[1]
    assert base["with"]["ref"] == "${{ github.event.pull_request.base.sha }}"
    assert base["with"]["path"] == "base"
    assert "OLD_SRC=./base" in steps[2]["run"]


def test_the_workflow_always_stops_the_stacks():
    steps = workflow()["jobs"]["gate"]["steps"]
    last = steps[-1]
    assert last["if"] == "always()"
    assert "down -v" in last["run"]


def script():
    return step_named("Run the gate")["run"]


def run_script(tmp_path, old, new, extra_env=None):
    if shutil.which("uv") is None:
        pytest.skip("uv is not installed")
    event = tmp_path / "event.json"
    pull = {"number": 4, "head": {"sha": "abc1234"}}
    event.write_text(json.dumps({"pull_request": pull}))
    output = tmp_path / "output"
    env = dict(os.environ)
    env.pop("GITHUB_TOKEN", None)
    env.update(
        {
            "ACTION_PATH": str(ROOT),
            "GITHUB_EVENT_PATH": str(event),
            "GITHUB_OUTPUT": str(output),
            "GITHUB_REPOSITORY": "o/r",
            "RUN_URL": "http://run",
            "INPUT_OLD_URL": old,
            "INPUT_NEW_URL": new,
            "INPUT_OLD_DB": "",
            "INPUT_NEW_DB": "",
            "INPUT_FIXTURES": str(ROOT / "fixtures" / "requests.jsonl"),
            "INPUT_POLICY": str(ROOT / "env" / "policy.json"),
            "INPUT_DB_RULES": str(ROOT / "env" / "db_rules.json"),
            "INPUT_RULES": "",
            "INPUT_HEALTH_TIMEOUT": "3",
        }
    )
    env.update(extra_env or {})
    done = subprocess.run(
        ["bash", "-e", "-c", script()],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    return done, output


@pytest.fixture
def servers(tmp_path):
    old_url = "sqlite:///" + str(tmp_path / "old.db")
    new_url = "sqlite:///" + str(tmp_path / "new.db")
    new_app = create_app(new_url)
    old = LiveServer(create_app(old_url))
    new = LiveServer(new_app)
    old.start()
    new.start()
    yield old, new, old_url, new_url, new_app
    old.stop()
    new.stop()


def test_the_script_runs_end_to_end_for_identical_builds(servers, tmp_path):
    old, new, _, _, _ = servers
    done, output = run_script(tmp_path, old.url, new.url)
    assert done.returncode == 0, done.stderr
    assert output.read_text() == "verdict=PASS\n"
    assert (tmp_path / "behavior-diff-out" / "decision.json").exists()


def test_the_script_passes_database_urls_when_given(servers, tmp_path):
    old, new, old_db, new_db, _ = servers
    extra = {"INPUT_OLD_DB": old_db, "INPUT_NEW_DB": new_db}
    done, output = run_script(tmp_path, old.url, new.url, extra)
    assert done.returncode == 0, done.stderr
    report = tmp_path / "behavior-diff-out" / "report.json"
    assert json.loads(report.read_text())["status"] == "PASSED_NO_DIFF"
    assert json.loads(report.read_text())["requests"] == 13


def test_a_database_url_that_cannot_be_opened_is_an_infra_error(servers, tmp_path):
    old, new, _, new_db, _ = servers
    bad = "sqlite:////no/such/folder/old.db"
    extra = {"INPUT_OLD_DB": bad, "INPUT_NEW_DB": new_db}
    done, output = run_script(tmp_path, old.url, new.url, extra)
    assert done.returncode == 1
    assert output.read_text() == "verdict=ERROR\n"


def test_the_script_reports_a_broken_refund_as_fail(tmp_path):
    new_app = create_app("sqlite:///" + str(tmp_path / "new.db"))
    break_refunds(new_app)
    old = LiveServer(create_app("sqlite:///" + str(tmp_path / "old.db")))
    new = LiveServer(new_app)
    old.start()
    new.start()
    try:
        done, output = run_script(tmp_path, old.url, new.url)
    finally:
        old.stop()
        new.stop()
    assert done.returncode == 0, done.stderr
    assert output.read_text() == "verdict=FAIL\n"


def test_the_script_exits_one_when_a_build_is_down(servers, tmp_path):
    old, _, _, _, _ = servers
    done, output = run_script(tmp_path, old.url, "http://127.0.0.1:1")
    assert done.returncode == 1
    assert output.read_text() == "verdict=ERROR\n"
