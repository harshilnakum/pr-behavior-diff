import json
import os
from dataclasses import dataclass

import httpx

DEFAULT_TIMEOUT = 30.0
DEFAULT_MAX_TOKENS = 1024
MAX_ERROR_CHARS = 200


class ChatError(RuntimeError):
    pass


@dataclass
class Endpoint:
    base_url: str
    api_key: str
    model: str


@dataclass
class ChatReply:
    message: dict
    tokens: int


class ChatClient:
    def __init__(self, endpoint, http=None, timeout=DEFAULT_TIMEOUT):
        self.endpoint = endpoint
        self.http = http
        self.timeout = timeout
        self.requests = 0

    async def send(self, messages, tools, timeout=None):
        wait = self.timeout
        if timeout is not None:
            wait = min(wait, timeout)
        body = {
            "model": self.endpoint.model,
            "messages": messages,
            "tools": tools,
            "tool_choice": "auto",
            "temperature": 0,
            "max_tokens": DEFAULT_MAX_TOKENS,
        }
        headers = {"Authorization": "Bearer " + self.endpoint.api_key}
        url = self.endpoint.base_url.rstrip("/") + "/chat/completions"
        self.requests += 1
        response = await self.post(url, body, headers, wait)
        return read_reply(response, messages)

    async def post(self, url, body, headers, wait):
        try:
            if self.http is not None:
                return await self.http.post(
                    url, json=body, headers=headers, timeout=wait
                )
            async with httpx.AsyncClient() as http:
                return await http.post(url, json=body, headers=headers, timeout=wait)
        except httpx.HTTPError as error:
            raise ChatError("transport error: " + type(error).__name__) from error


def read_reply(response, messages):
    if response.status_code >= 400:
        text = response.text[:MAX_ERROR_CHARS]
        raise ChatError("provider status " + str(response.status_code) + ": " + text)
    try:
        data = response.json()
        message = data["choices"][0]["message"]
    except (ValueError, KeyError, IndexError, TypeError) as error:
        raise ChatError("provider sent an unreadable body") from error
    if not isinstance(message, dict):
        raise ChatError("provider sent an unreadable message")
    tokens = read_tokens(data)
    if tokens is None:
        tokens = estimate_tokens(messages, message)
    return ChatReply(message=message, tokens=tokens)


def read_tokens(data):
    usage = data.get("usage")
    if not isinstance(usage, dict):
        return None
    total = usage.get("total_tokens")
    if isinstance(total, int) and total >= 0:
        return total
    return None


def estimate_tokens(messages, message):
    text = json.dumps(messages) + json.dumps(message)
    return len(text) // 4


def endpoint_from_env(environ=None):
    if environ is None:
        environ = os.environ
    base_url = environ.get("LLM_BASE_URL", "")
    api_key = environ.get("LLM_API_KEY", "")
    model = environ.get("LLM_MODEL", "")
    if base_url == "" or api_key == "" or model == "":
        return None
    return Endpoint(base_url=base_url, api_key=api_key, model=model)
