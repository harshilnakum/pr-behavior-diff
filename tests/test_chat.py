import asyncio
import json

import httpx
import pytest

from pr_behavior_diff.chat import (
    ChatClient,
    ChatError,
    Endpoint,
    endpoint_from_env,
    estimate_tokens,
)

ENDPOINT = Endpoint("https://llm.example/v1/", "sk-secret-123", "model-x")
TOOLS = [{"type": "function", "function": {"name": "t"}}]
MESSAGES = [{"role": "user", "content": "hi"}]


def good_body(tokens=42):
    body = {"choices": [{"message": {"role": "assistant", "content": "ok"}}]}
    if tokens is not None:
        body["usage"] = {"total_tokens": tokens}
    return body


def make_client(handler, timeout=30.0):
    transport = httpx.MockTransport(handler)
    http = httpx.AsyncClient(transport=transport)
    return ChatClient(ENDPOINT, http=http, timeout=timeout)


def send(client, timeout=None):
    return asyncio.run(client.send(MESSAGES, TOOLS, timeout))


def test_a_good_reply_is_read_with_its_token_count():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=good_body(42))

    reply = send(make_client(handler))
    assert reply.message["content"] == "ok"
    assert reply.tokens == 42
    assert seen["url"] == "https://llm.example/v1/chat/completions"
    assert seen["auth"] == "Bearer sk-secret-123"
    assert seen["body"]["model"] == "model-x"
    assert seen["body"]["tools"] == TOOLS
    assert seen["body"]["temperature"] == 0


def test_missing_usage_falls_back_to_an_estimate():
    def handler(request):
        return httpx.Response(200, json=good_body(None))

    reply = send(make_client(handler))
    assert reply.tokens == estimate_tokens(MESSAGES, reply.message)
    assert reply.tokens > 0


def test_a_negative_or_odd_usage_is_ignored():
    def handler(request):
        body = good_body(None)
        body["usage"] = {"total_tokens": -5}
        return httpx.Response(200, json=body)

    reply = send(make_client(handler))
    assert reply.tokens > 0


@pytest.mark.parametrize("status", [400, 401, 429, 500, 503])
def test_error_statuses_raise_without_the_key(status):
    def handler(request):
        return httpx.Response(status, text="denied for sk-secret-123 " + "x" * 500)

    with pytest.raises(ChatError) as problem:
        send(make_client(handler))
    text = str(problem.value)
    assert str(status) in text
    assert len(text) < 300


def test_transport_errors_become_chat_errors():
    def handler(request):
        raise httpx.ConnectError("no route")

    with pytest.raises(ChatError) as problem:
        send(make_client(handler))
    assert "transport" in str(problem.value)


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"choices": []},
        {"choices": [{}]},
        {"choices": [{"message": "text"}]},
        [],
    ],
)
def test_unreadable_bodies_raise(body):
    def handler(request):
        return httpx.Response(200, json=body)

    with pytest.raises(ChatError):
        send(make_client(handler))


def test_a_body_that_is_not_json_raises():
    def handler(request):
        return httpx.Response(200, text="<html>")

    with pytest.raises(ChatError):
        send(make_client(handler))


def test_the_smaller_timeout_wins():
    seen = []

    def handler(request):
        seen.append(request.extensions["timeout"]["read"])
        return httpx.Response(200, json=good_body())

    client = make_client(handler, timeout=30.0)
    send(client, timeout=5.0)
    send(client, timeout=100.0)
    send(client)
    assert seen == [5.0, 30.0, 30.0]


def test_the_client_counts_its_requests():
    def handler(request):
        return httpx.Response(200, json=good_body())

    client = make_client(handler)
    send(client)
    send(client)
    assert client.requests == 2


def test_the_endpoint_comes_from_the_environment():
    env = {"LLM_BASE_URL": "u", "LLM_API_KEY": "k", "LLM_MODEL": "m"}
    endpoint = endpoint_from_env(env)
    assert (endpoint.base_url, endpoint.api_key, endpoint.model) == ("u", "k", "m")


@pytest.mark.parametrize("missing", ["LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL"])
def test_a_missing_setting_means_no_endpoint(missing):
    env = {"LLM_BASE_URL": "u", "LLM_API_KEY": "k", "LLM_MODEL": "m"}
    del env[missing]
    assert endpoint_from_env(env) is None
