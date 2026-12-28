import copy
import json

import pytest

from evals import compare
from evals.compare import CompareError

BUCKET = {"tp": 1, "fn": 1, "fp": 0, "tn": 0}


def make_summary(mode, wrong, rates=None, cost=None):
    ids = ["a", "b", "c"]
    results = {}
    for pr_id in ids:
        results[pr_id] = {"verdict": "PASS"}
    misses = []
    for pr_id in wrong:
        misses.append({"id": pr_id, "kind": "missed", "verdict": "PASS"})
    buckets = {}
    for name in compare.BUCKETS:
        buckets[name] = dict(BUCKET)
    base_rates = {
        "precision": 0.5,
        "recall": 0.5,
        "f1": 0.5,
        "false_positive_rate": 0.1,
        "accuracy": 0.5,
    }
    base_cost = {
        "mean_seconds": 0.0,
        "p95_seconds": 0.0,
        "mean_tokens": 0.0,
        "p95_tokens": 0,
        "usd": 0.0,
    }
    base_rates.update(rates or {})
    base_cost.update(cost or {})
    return {
        "mode": mode,
        "model": "" if mode == "rules" else "some-model",
        "results": results,
        "score": {"rates": base_rates, "buckets": buckets, "misses": misses},
        "cost": base_cost,
    }


def test_changes_split_into_fixed_broken_and_still_wrong():
    rules = make_summary("rules", ["a", "b"])
    model = make_summary("model", ["b", "c"])
    moved = compare.changes(rules, model)
    assert moved["fixed"] == ["a"]
    assert moved["broken"] == ["c"]
    assert moved["still"] == ["b"]


def test_render_shows_both_columns_and_the_lists():
    rules = make_summary("rules", ["a"], {"f1": 0.4})
    model = make_summary("model", [], {"f1": 0.9}, {"usd": 0.12, "mean_seconds": 3.5})
    text = compare.render(rules, model)
    assert "| f1 | 0.400 | 0.900 |" in text
    assert "| usd | 0.000 | 0.120 |" in text
    assert "| mean_seconds | 0.000 | 3.500 |" in text
    assert "Model: some-model" in text
    assert "Fixed by the model (1)" in text
    assert "- a" in text
    assert "Broken by the model (0)" in text
    assert "| benign | 1 of 2 | 1 of 2 |" in text


def test_none_rates_print_as_na():
    rules = make_summary("rules", [], {"precision": None})
    model = make_summary("model", [])
    assert "| precision | n/a | 0.500 |" in compare.render(rules, model)


def test_runs_over_different_pull_requests_are_refused():
    rules = make_summary("rules", [])
    model = copy.deepcopy(rules)
    model["mode"] = "model"
    model["results"]["z"] = {"verdict": "PASS"}
    with pytest.raises(CompareError):
        compare.render(rules, model)


def test_load_rejects_bad_files(tmp_path):
    path = tmp_path / "x.json"
    path.write_text("{oops")
    with pytest.raises(CompareError):
        compare.load(str(path))
    path.write_text(json.dumps({"mode": "rules"}))
    with pytest.raises(CompareError):
        compare.load(str(path))


def test_main_writes_markdown(tmp_path, capsys):
    rules = tmp_path / "r.json"
    model = tmp_path / "m.json"
    out = tmp_path / "c.md"
    rules.write_text(json.dumps(make_summary("rules", ["a"])))
    model.write_text(json.dumps(make_summary("model", [])))
    code = compare.main(
        ["--rules", str(rules), "--model", str(model), "--md", str(out)]
    )
    assert code == 0
    assert "Fixed by the model (1)" in capsys.readouterr().out
    assert "Fixed by the model (1)" in out.read_text()


def test_main_reports_a_missing_model_run(tmp_path, capsys):
    rules = tmp_path / "r.json"
    rules.write_text(json.dumps(make_summary("rules", [])))
    code = compare.main(["--rules", str(rules), "--model", str(tmp_path / "none.json")])
    assert code == 2
    assert "error" in capsys.readouterr().err


def test_bucket_table_counts_blocked_and_passed_pull_requests_as_right():
    rules = make_summary("rules", [])
    model = make_summary("model", [])
    rules["score"]["buckets"]["benign"] = {"tp": 0, "fn": 0, "fp": 2, "tn": 8}
    model["score"]["buckets"]["benign"] = {"tp": 0, "fn": 0, "fp": 0, "tn": 10}
    text = compare.render(rules, model)
    assert "| benign | 8 of 10 | 10 of 10 |" in text
    rules["score"]["buckets"]["regression"] = {"tp": 7, "fn": 3, "fp": 0, "tn": 0}
    assert "| regression | 7 of 10 | 1 of 10 |" in compare.render(rules, model)
