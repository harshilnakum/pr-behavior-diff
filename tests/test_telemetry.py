import re

import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)

from pr_behavior_diff import telemetry
from pr_behavior_diff.telemetry import (
    CONSOLE_VAR,
    ENDPOINT_VAR,
    PARENT_VAR,
    SERVICE_NAME,
    build_provider,
    new_traceparent,
    parent_context,
    set_tracer_override,
    stage,
)


@pytest.fixture
def spans(monkeypatch):
    monkeypatch.delenv(PARENT_VAR, raising=False)
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    set_tracer_override(provider.get_tracer("test"))
    yield exporter
    set_tracer_override(None)


def test_no_settings_means_no_provider():
    assert build_provider({}) is None


def test_console_setting_builds_a_provider_with_the_service_name():
    provider = build_provider({CONSOLE_VAR: "1"})
    assert provider is not None
    assert provider.resource.attributes["service.name"] == SERVICE_NAME


def test_endpoint_setting_builds_a_provider():
    provider = build_provider({ENDPOINT_VAR: "http://localhost:4318"})
    assert provider is not None


def test_console_setting_must_be_exactly_one():
    assert build_provider({CONSOLE_VAR: "0"}) is None
    assert build_provider({CONSOLE_VAR: "yes"}) is None


def test_setup_returns_none_without_settings():
    assert telemetry.setup_telemetry({}) is None


def test_new_traceparent_has_the_w3c_shape():
    value = new_traceparent()
    assert re.fullmatch(r"00-[0-9a-f]{32}-[0-9a-f]{16}-01", value)


def test_new_traceparents_differ():
    assert new_traceparent() != new_traceparent()


def test_parent_context_is_none_without_the_variable():
    assert parent_context({}) is None


def test_parent_context_is_none_for_garbage():
    assert parent_context({PARENT_VAR: "not a trace"}) is None


def test_parent_context_is_none_for_an_all_zero_trace_id():
    value = "00-" + "0" * 32 + "-" + "1" * 16 + "-01"
    assert parent_context({PARENT_VAR: value}) is None


def test_a_stage_joins_the_trace_from_the_environment(spans):
    value = "00-" + "a" * 32 + "-" + "b" * 16 + "-01"
    with stage("ci.replay", environ={PARENT_VAR: value}):
        pass
    span = spans.get_finished_spans()[0]
    assert format(span.context.trace_id, "032x") == "a" * 32
    assert format(span.parent.span_id, "016x") == "b" * 16


def test_a_stage_without_a_parent_starts_a_new_trace(spans):
    with stage("ci.replay", environ={}):
        pass
    span = spans.get_finished_spans()[0]
    assert span.parent is None


def test_a_nested_stage_uses_the_current_span_not_the_environment(spans):
    value = "00-" + "a" * 32 + "-" + "b" * 16 + "-01"
    environ = {PARENT_VAR: value}
    with stage("outer", environ=environ):
        with stage("inner", environ=environ):
            pass
    inner = spans.get_finished_spans()[0]
    outer = spans.get_finished_spans()[1]
    assert inner.parent.span_id == outer.context.span_id


def test_stage_attributes_are_recorded(spans):
    with stage("ci.diff", {"diffs": 3}, environ={}) as span:
        span.set_attribute("requests", 13)
    recorded = spans.get_finished_spans()[0]
    assert recorded.attributes["diffs"] == 3
    assert recorded.attributes["requests"] == 13


def test_main_prints_a_traceparent(capsys):
    assert telemetry.main() == 0
    out = capsys.readouterr().out.strip()
    assert re.fullmatch(r"00-[0-9a-f]{32}-[0-9a-f]{16}-01", out)
