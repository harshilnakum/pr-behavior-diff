from types import SimpleNamespace

import pytest

from evals import score
from evals.score import ScoreError


def row(pr_id, should_block, bucket="regression"):
    return SimpleNamespace(id=pr_id, should_block=should_block, bucket=bucket)


ROWS = [
    row("a", True),
    row("b", True),
    row("c", False, "benign"),
    row("d", False, "benign"),
]


def test_only_fail_blocks():
    assert score.is_blocked("FAIL")
    assert not score.is_blocked("WARN")
    assert not score.is_blocked("PASS")
    assert not score.is_blocked("ERROR")


def test_the_confusion_counts_each_cell():
    verdicts = {"a": "FAIL", "b": "PASS", "c": "FAIL", "d": "WARN"}
    counts = score.confusion(ROWS, verdicts)
    assert counts == {"tp": 1, "fn": 1, "fp": 1, "tn": 1}


def test_a_missing_verdict_is_refused():
    with pytest.raises(ScoreError, match="no verdict for b"):
        score.confusion(ROWS, {"a": "FAIL"})


def test_rates_for_a_mixed_run():
    result = score.rates({"tp": 8, "fp": 2, "fn": 2, "tn": 8})
    assert result["precision"] == 0.8
    assert result["recall"] == 0.8
    assert result["f1"] == 0.8
    assert result["false_positive_rate"] == 0.2
    assert result["accuracy"] == 0.8


def test_rates_with_different_precision_and_recall():
    result = score.rates({"tp": 6, "fp": 2, "fn": 4, "tn": 8})
    assert result["precision"] == 0.75
    assert result["recall"] == 0.6
    assert result["f1"] == 0.667


def test_rates_with_nothing_blocked_have_no_precision():
    result = score.rates({"tp": 0, "fp": 0, "fn": 3, "tn": 5})
    assert result["precision"] is None
    assert result["recall"] == 0.0
    assert result["f1"] is None


def test_rates_with_no_positives_have_no_recall():
    result = score.rates({"tp": 0, "fp": 1, "fn": 0, "tn": 4})
    assert result["recall"] is None
    assert result["false_positive_rate"] == 0.2


def test_the_buckets_are_scored_apart():
    verdicts = {"a": "FAIL", "b": "PASS", "c": "FAIL", "d": "PASS"}
    result = score.by_bucket(ROWS, verdicts)
    assert result["regression"] == {"tp": 1, "fn": 1, "fp": 0, "tn": 0}
    assert result["benign"] == {"tp": 0, "fn": 0, "fp": 1, "tn": 1}


def test_misses_name_the_kind_of_mistake():
    verdicts = {"a": "FAIL", "b": "WARN", "c": "FAIL", "d": "PASS"}
    result = score.misses(ROWS, verdicts)
    assert result == [
        {"id": "b", "kind": "missed", "verdict": "WARN"},
        {"id": "c", "kind": "false alarm", "verdict": "FAIL"},
    ]


def test_score_joins_the_parts():
    verdicts = {"a": "FAIL", "b": "FAIL", "c": "PASS", "d": "PASS"}
    result = score.score(ROWS, verdicts)
    assert result["counts"]["tp"] == 2
    assert result["rates"]["f1"] == 1.0
    assert result["misses"] == []
    assert set(result["buckets"]) == {"regression", "benign"}


def test_percentile_picks_a_rank():
    values = [5, 1, 4, 2, 3]
    assert score.percentile(values, 0.0) == 1
    assert score.percentile(values, 0.5) == 3
    assert score.percentile(values, 1.0) == 5
    assert score.percentile([], 0.5) is None


def test_mean_rounds_and_handles_empty():
    assert score.mean([1, 2, 2]) == 1.667
    assert score.mean([]) is None


def costs():
    return {
        "a": {"tokens": 1000, "seconds": 2.0, "llm_calls": 2},
        "b": {"tokens": 3000, "seconds": 4.0, "llm_calls": 4},
        "c": {"tokens": 0, "seconds": 0.0, "llm_calls": 0},
    }


def test_the_cost_summary_totals_and_means():
    result = score.cost_summary(costs())
    assert result["prs"] == 3
    assert result["total_tokens"] == 4000
    assert result["mean_tokens"] == 1333.333
    assert result["p50_seconds"] == 2.0
    assert result["p95_seconds"] == 4.0
    assert result["total_llm_calls"] == 6
    assert result["usd"] == 0.0


def test_the_cost_summary_prices_tokens():
    result = score.cost_summary(costs(), 2.5)
    assert result["usd"] == 0.01
