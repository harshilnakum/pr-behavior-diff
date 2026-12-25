import os
import secrets

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    ConsoleSpanExporter,
    SimpleSpanProcessor,
)
from opentelemetry.trace.propagation.tracecontext import (
    TraceContextTextMapPropagator,
)

SERVICE_NAME = "behavior-diff-ci"
ENDPOINT_VAR = "OTEL_EXPORTER_OTLP_ENDPOINT"
CONSOLE_VAR = "PR_BEHAVIOR_DIFF_TRACE_CONSOLE"
PARENT_VAR = "TRACEPARENT"

OVERRIDE = {"tracer": None}


def set_tracer_override(tracer):
    OVERRIDE["tracer"] = tracer


def get_tracer():
    if OVERRIDE["tracer"] is not None:
        return OVERRIDE["tracer"]
    return trace.get_tracer(SERVICE_NAME)


def build_provider(environ=None):
    if environ is None:
        environ = os.environ
    endpoint = environ.get(ENDPOINT_VAR, "")
    console = environ.get(CONSOLE_VAR, "") == "1"
    if endpoint == "" and not console:
        return None
    resource = Resource.create({"service.name": SERVICE_NAME})
    provider = TracerProvider(resource=resource)
    if endpoint != "":
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    if console:
        provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
    return provider


def setup_telemetry(environ=None):
    provider = build_provider(environ)
    if provider is not None:
        trace.set_tracer_provider(provider)
    return provider


def new_traceparent():
    trace_id = secrets.token_hex(16)
    span_id = secrets.token_hex(8)
    return "00-" + trace_id + "-" + span_id + "-01"


def parent_context(environ=None):
    if environ is None:
        environ = os.environ
    value = environ.get(PARENT_VAR, "")
    if value == "":
        return None
    carrier = {"traceparent": value}
    context = TraceContextTextMapPropagator().extract(carrier)
    span = trace.get_current_span(context)
    if not span.get_span_context().is_valid:
        return None
    return context


def stage(name, attributes=None, environ=None):
    context = None
    current = trace.get_current_span().get_span_context()
    if not current.is_valid:
        context = parent_context(environ)
    tracer = get_tracer()
    return tracer.start_as_current_span(name, context=context, attributes=attributes)


def main():
    print(new_traceparent())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
