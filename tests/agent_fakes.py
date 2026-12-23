import json

from pr_behavior_diff.chat import ChatError, ChatReply
from pr_behavior_diff.models import DiffItem


def make_diff(diff_id="HTTP-001", old="a", new="b", target="r1 $.note"):
    return DiffItem(
        diff_id=diff_id,
        layer="http",
        target=target,
        change_type="modified",
        old_value=old,
        new_value=new,
        triggering_request_id="r1",
    )


def tool_call(name, arguments=None, call_id="c1", raw=None):
    text = raw
    if text is None:
        text = json.dumps(arguments or {})
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": text},
    }


def tool_message(*calls):
    return {"role": "assistant", "content": None, "tool_calls": list(calls)}


def answer_message(reviews=None, summary="done"):
    body = {"reviews": reviews or [], "summary": summary}
    return {"role": "assistant", "content": json.dumps(body)}


def text_message(text):
    return {"role": "assistant", "content": text}


def review_dict(diff_id="HTTP-001", label="INTENDED", reason="matches the title"):
    return {"diff_id": diff_id, "label": label, "reason": reason}


class FakeChat:
    def __init__(self, replies, tokens=100):
        self.replies = list(replies)
        self.tokens = tokens
        self.sent = []
        self.timeouts = []

    async def send(self, messages, tools, timeout=None):
        self.sent.append(json.loads(json.dumps(messages)))
        self.timeouts.append(timeout)
        if len(self.replies) == 0:
            raise AssertionError("the model was asked more often than scripted")
        item = self.replies.pop(0)
        if isinstance(item, Exception):
            raise item
        tokens = self.tokens
        if isinstance(item, tuple):
            item, tokens = item
        return ChatReply(message=item, tokens=tokens)


class FakeTools:
    def __init__(self, handlers=None, on_call=None):
        self.handlers = handlers or {}
        self.names = set(self.handlers)
        self.specs = []
        for name in sorted(self.names):
            self.specs.append(
                {
                    "type": "function",
                    "function": {"name": name, "parameters": {"type": "object"}},
                }
            )
        self.calls = []
        self.on_call = on_call

    async def call(self, name, arguments):
        self.calls.append((name, arguments))
        if self.on_call is not None:
            self.on_call()
        handler = self.handlers[name]
        if isinstance(handler, Exception):
            raise handler
        return handler


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


def chat_error(text="boom"):
    return ChatError(text)
