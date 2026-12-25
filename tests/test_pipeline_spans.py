import asyncio
import json

import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)

from agent_fakes import (
    FakeChat,
    FakeTools,
    answer_message,
    chat_error,
    make_diff,
    review_dict,
    tool_call,
    tool_message,
)
from pr_behavior_diff import health, policy, publish, replay, report
from pr_behavior_diff.agent import run_agent
from pr_behavior_diff.telemetry import PARENT_VAR, set_tracer_override
from test_publish import write_decision


@pytest.fixture
def spans(monkeypatch):
    monkeypatch.delenv(PARENT_VAR, raising=False)
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    set_tracer_override(provider.get_tracer("test"))
    yield exporter
    set_tracer_override(None)


def names_of(exporter):
    names = []
    for span in exporter.get_finished_spans():
        names.append(span.name)
    return names


def find_span(exporter, name, nth=0):
    found = []
    for span in exporter.get_finished_spans():
        if span.name == name:
            found.append(span)
    return found[nth]


def run(chat, tools):
    return asyncio.run(run_agent(chat, tools, [make_diff()]))


def test_one_tool_round_gives_two_model_spans_and_one_tool_span(spans):
    chat = FakeChat(
        [
            tool_message(tool_call("git_get_pr_context")),
            answer_message([review_dict()]),
        ]
    )
    run(chat, FakeTools({"git_get_pr_context": {"title": "t"}}))
    assert names_of(spans) == [
        "llm.completion",
        "mcp.tool.git_get_pr_context",
        "llm.completion",
        "agent.investigate",
    ]


def test_model_and_tool_spans_sit_under_the_agent_span(spans):
    chat = FakeChat(
        [
            tool_message(tool_call("git_get_pr_context")),
            answer_message([review_dict()]),
        ]
    )
    run(chat, FakeTools({"git_get_pr_context": {"title": "t"}}))
    root = find_span(spans, "agent.investigate")
    tool = find_span(spans, "mcp.tool.git_get_pr_context")
    model = find_span(spans, "llm.completion")
    assert tool.parent.span_id == root.context.span_id
    assert model.parent.span_id == root.context.span_id


def test_agent_span_counts_turns_tools_and_tokens(spans):
    chat = FakeChat(
        [
            tool_message(tool_call("git_get_pr_context")),
            answer_message([review_dict()]),
        ],
        tokens=50,
    )
    run(chat, FakeTools({"git_get_pr_context": {"title": "t"}}))
    attrs = find_span(spans, "agent.investigate").attributes
    assert attrs["status"] == "DONE"
    assert attrs["turns"] == 2
    assert attrs["tool_calls"] == 1
    assert attrs["tokens"] == 100
    assert attrs["differences"] == 1


def test_model_span_records_the_token_count(spans):
    chat = FakeChat([answer_message([review_dict()])], tokens=77)
    run(chat, FakeTools({"git_get_pr_context": {}}))
    assert find_span(spans, "llm.completion").attributes["tokens"] == 77


def test_a_failed_model_call_is_marked_failed(spans):
    chat = FakeChat([chat_error("down")])
    result = run(chat, FakeTools({"git_get_pr_context": {}}))
    assert result.status == "LLM_ERROR"
    assert find_span(spans, "llm.completion").attributes["failed"] is True
    assert find_span(spans, "agent.investigate").attributes["status"] == "LLM_ERROR"


def test_an_unknown_tool_gets_no_span_named_after_the_model_text(spans):
    chat = FakeChat(
        [
            tool_message(tool_call("delete_everything")),
            answer_message([review_dict()]),
        ]
    )
    run(chat, FakeTools({"git_get_pr_context": {}}))
    for name in names_of(spans):
        assert "delete_everything" not in name


def test_a_failing_tool_span_is_marked_failed(spans):
    chat = FakeChat(
        [
            tool_message(tool_call("git_get_pr_context")),
            answer_message([review_dict()]),
        ]
    )
    run(chat, FakeTools({"git_get_pr_context": RuntimeError("x")}))
    tool = find_span(spans, "mcp.tool.git_get_pr_context")
    assert tool.attributes["failed"] is True


def test_span_attributes_never_hold_diff_or_pr_text(spans):
    chat = FakeChat([answer_message([review_dict()])])
    diff = make_diff(old="SECRET-OLD", new="SECRET-NEW")
    asyncio.run(run_agent(chat, FakeTools({"git_get_pr_context": {}}), [diff]))
    for span in spans.get_finished_spans():
        for value in span.attributes.values():
            assert "SECRET" not in str(value)


def test_the_policy_gate_span_holds_the_verdict(spans):
    policy.decide([make_diff()], [], None)
    attrs = find_span(spans, "ci.policy_gate").attributes
    assert attrs["differences"] == 1
    assert attrs["verdict"] == "WARN"
    assert attrs["fallback"] is True


def test_the_policy_gate_with_no_differences_passes(spans):
    policy.decide([], [], None)
    assert find_span(spans, "ci.policy_gate").attributes["verdict"] == "PASS"


def test_the_diff_stage_records_counts_and_joins_the_run_trace(
    spans, tmp_path, monkeypatch
):
    pairs = tmp_path / "pairs.json"
    pairs.write_text("[]")
    value = "00-" + "c" * 32 + "-" + "d" * 16 + "-01"
    monkeypatch.setenv(PARENT_VAR, value)
    assert report.main(["--pairs", str(pairs), "--out-dir", str(tmp_path)]) == 0
    span = find_span(spans, "ci.diff")
    assert span.attributes["differences"] == 0
    assert span.attributes["requests"] == 0
    assert format(span.context.trace_id, "032x") == "c" * 32


def test_the_diff_stage_still_closes_when_the_input_is_missing(spans, tmp_path):
    missing = str(tmp_path / "none.json")
    assert report.main(["--pairs", missing, "--out-dir", str(tmp_path)]) == 2
    assert "ci.diff" in names_of(spans)


def test_the_provision_stage_records_an_unhealthy_result(spans):
    code = health.main(["http://127.0.0.1:1/health", "--timeout", "0"])
    assert code == 1
    attrs = find_span(spans, "ci.provision").attributes
    assert attrs["healthy"] is False
    assert attrs["urls"] == 1


def test_the_publish_stage_records_a_dry_run(spans, tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    args = [
        "--decision",
        write_decision(tmp_path),
        "--repo",
        "o/r",
        "--pr",
        "1",
        "--sha",
        "abc123",
        "--out-dir",
        str(tmp_path / "out"),
    ]
    assert publish.main(args) == 0
    assert find_span(spans, "ci.publish").attributes["dry_run"] is True


def test_json_of_attributes_is_plain_data(spans):
    policy.decide([make_diff()], [], None)
    for span in spans.get_finished_spans():
        json.dumps(dict(span.attributes))


def test_the_replay_stage_counts_fixtures_and_errors(spans, tmp_path):
    path = tmp_path / "fixtures.jsonl"
    row = {"request_id": "r1", "method": "GET", "path": "/health"}
    path.write_text(json.dumps(row) + "\n")
    args = ["--old", "http://127.0.0.1:1", "--new", "http://127.0.0.1:1"]
    args += ["--fixtures", str(path)]
    assert replay.main(args) == 1
    attrs = find_span(spans, "ci.replay").attributes
    assert attrs["fixtures"] == 1
    assert attrs["errors"] == 2
