import json
import os
from types import SimpleNamespace

import pytest

from evals import golden, runner
from evals.runner import RunnerError


def row(pr_id, should_block, bucket="regression"):
    return SimpleNamespace(id=pr_id, should_block=should_block, bucket=bucket)


def write_decision(out_dir, verdict, agent=None, calls=0):
    os.makedirs(out_dir, exist_ok=True)
    data = {"decision": {"verdict": verdict}, "llm_calls": calls}
    if agent is not None:
        data["agent"] = agent
    with open(os.path.join(out_dir, "decision.json"), "w") as out:
        json.dump(data, out)


def test_a_decision_without_an_agent_costs_nothing(tmp_path):
    write_decision(str(tmp_path), "PASS")
    result = runner.read_decision(str(tmp_path))
    assert result == {
        "verdict": "PASS",
        "tokens": 0,
        "seconds": 0.0,
        "llm_calls": 0,
        "agent_status": "NO_AGENT",
    }


def test_a_decision_with_an_agent_carries_its_cost(tmp_path):
    agent = {"tokens": 1200, "seconds": 3.5, "status": "DONE"}
    write_decision(str(tmp_path), "FAIL", agent, 3)
    result = runner.read_decision(str(tmp_path))
    assert result["tokens"] == 1200
    assert result["seconds"] == 3.5
    assert result["llm_calls"] == 3
    assert result["agent_status"] == "DONE"


def test_the_model_variables_are_checked(monkeypatch):
    for name in runner.LLM_NAMES:
        monkeypatch.setenv(name, "x")
    assert runner.llm_ready()
    monkeypatch.setenv("LLM_MODEL", "")
    assert not runner.llm_ready()
    monkeypatch.delenv("LLM_API_KEY")
    assert not runner.llm_ready()


def test_no_model_hides_the_variables_and_puts_them_back(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "secret")
    monkeypatch.setenv("LLM_MODEL", "m")
    with runner.NoModel():
        assert "LLM_API_KEY" not in os.environ
        assert "LLM_MODEL" not in os.environ
    assert os.environ["LLM_API_KEY"] == "secret"
    assert os.environ["LLM_MODEL"] == "m"


def test_no_model_restores_after_an_error(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "secret")
    with pytest.raises(ValueError):
        with runner.NoModel():
            raise ValueError("boom")
    assert os.environ["LLM_API_KEY"] == "secret"


def test_pick_rows_keeps_all_without_a_filter():
    rows = [row("a", True), row("b", False)]
    assert runner.pick_rows(rows, None) == rows


def test_pick_rows_filters_and_refuses_unknown_ids():
    rows = [row("a", True), row("b", False)]
    assert runner.pick_rows(rows, ["b"]) == [rows[1]]
    with pytest.raises(RunnerError, match="unknown pull request z"):
        runner.pick_rows(rows, ["a", "z"])


def fake_gate(verdicts, seen):
    def gate(item, work_dir, suite_dir, with_text):
        seen.append((item.id, with_text, os.environ.get("LLM_MODEL")))
        out_dir = os.path.join(work_dir, "out")
        write_decision(out_dir, verdicts[item.id])
        return out_dir

    return gate


def test_rules_mode_runs_without_the_model_variables(monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "m")
    seen = []
    verdicts = {"a": "FAIL", "b": "PASS"}
    monkeypatch.setattr(golden, "run_gate", fake_gate(verdicts, seen))
    rows = [row("a", True), row("b", False)]
    results = runner.run_all(rows, "rules", "suite")
    assert results["a"]["verdict"] == "FAIL"
    assert seen == [("a", True, None), ("b", True, None)]
    assert os.environ["LLM_MODEL"] == "m"


def test_model_mode_keeps_the_model_variables(monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "m")
    seen = []
    monkeypatch.setattr(golden, "run_gate", fake_gate({"a": "PASS"}, seen))
    runner.run_all([row("a", True)], "model", "suite")
    assert seen == [("a", True, "m")]


def test_each_run_records_wall_time_and_cleans_up(monkeypatch):
    dirs = []

    def gate(item, work_dir, suite_dir, with_text):
        dirs.append(work_dir)
        out_dir = os.path.join(work_dir, "out")
        write_decision(out_dir, "PASS")
        return out_dir

    monkeypatch.setattr(golden, "run_gate", gate)
    result = runner.run_one(row("a", False), "rules", "suite")
    assert result["wall_seconds"] >= 0.0
    assert not os.path.exists(dirs[0])


def sample_results():
    return {
        "a": {"verdict": "FAIL", "tokens": 100, "seconds": 1.0, "llm_calls": 1},
        "b": {"verdict": "PASS", "tokens": 0, "seconds": 0.0, "llm_calls": 0},
    }


def test_the_summary_scores_and_prices(monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "tiny")
    rows = [row("a", True), row("b", False)]
    summary = runner.build_summary(rows, sample_results(), "model", 10.0)
    assert summary["model"] == "tiny"
    assert summary["score"]["counts"]["tp"] == 1
    assert summary["cost"]["total_tokens"] == 100
    assert summary["cost"]["usd"] == 0.001


def test_the_rules_summary_names_no_model(monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "tiny")
    rows = [row("a", True), row("b", False)]
    summary = runner.build_summary(rows, sample_results(), "rules", 0.0)
    assert summary["model"] == ""


def test_the_markdown_has_the_tables_and_the_misses():
    rows = [row("a", True), row("b", False)]
    results = sample_results()
    results["b"]["verdict"] = "FAIL"
    summary = runner.build_summary(rows, results, "rules", 0.0)
    text = runner.render_markdown(summary)
    assert "| should block | 1 | 0 |" in text
    assert "| should not block | 1 | 0 |" in text
    assert "| precision | recall | F1 | false positive rate |" in text
    assert "| 0.5 | 1.0 | 0.667 | 1.0 |" in text
    assert "| b | false alarm | FAIL |" in text


def test_the_markdown_shows_n_a_for_an_undefined_rate():
    rows = [row("a", False)]
    results = {"a": {"verdict": "PASS", "tokens": 0, "seconds": 0.0, "llm_calls": 0}}
    summary = runner.build_summary(rows, results, "rules", 0.0)
    text = runner.render_markdown(summary)
    assert "n/a" in text
    assert "| pull request | mistake | verdict |" not in text


def test_the_markdown_names_the_model():
    rows = [row("a", True)]
    summary = runner.build_summary(rows, sample_results_one(), "model", 0.0)
    summary["model"] = "tiny"
    assert "Model: tiny" in runner.render_markdown(summary)


def sample_results_one():
    return {"a": {"verdict": "FAIL", "tokens": 5, "seconds": 0.5, "llm_calls": 1}}


def test_outputs_are_written_only_when_asked(tmp_path):
    rows = [row("a", True)]
    summary = runner.build_summary(rows, sample_results_one(), "rules", 0.0)
    runner.write_outputs(summary, None, None)
    assert os.listdir(tmp_path) == []
    json_path = str(tmp_path / "r.json")
    md_path = str(tmp_path / "r.md")
    runner.write_outputs(summary, json_path, md_path)
    assert json.loads(open(json_path).read())["mode"] == "rules"
    assert open(md_path).read().startswith("Mode: rules")


def test_model_mode_needs_the_variables(monkeypatch, capsys):
    for name in runner.LLM_NAMES:
        monkeypatch.delenv(name, raising=False)
    assert runner.main(["--mode", "model"]) == 2
    assert "LLM_BASE_URL" in capsys.readouterr().err


def test_main_runs_and_prints_the_table(monkeypatch, tmp_path, capsys):
    rows = [row("a", True), row("b", False)]
    monkeypatch.setattr(golden, "load_manifest", lambda suite: rows)
    monkeypatch.setattr(runner, "run_all", lambda r, m, s: sample_results())
    json_path = str(tmp_path / "out.json")
    code = runner.main(["--only", "a", "--json", json_path])
    assert code == 0
    assert "| should block | 1 | 0 |" in capsys.readouterr().out
    assert os.path.exists(json_path)


def test_main_reports_an_unknown_pull_request(monkeypatch, capsys):
    monkeypatch.setattr(golden, "load_manifest", lambda suite: [row("a", True)])
    assert runner.main(["--only", "zzz"]) == 2
    assert "unknown pull request zzz" in capsys.readouterr().err


def test_main_reports_a_bad_suite(capsys, tmp_path):
    assert runner.main(["--suite", str(tmp_path)]) == 2
    assert capsys.readouterr().err != ""
