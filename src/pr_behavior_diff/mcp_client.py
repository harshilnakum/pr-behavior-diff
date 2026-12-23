import json
import sys
from contextlib import AsyncExitStack

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from pr_behavior_diff.mcp_server import TOOL_NAMES

MAX_ERROR_CHARS = 200


class McpTools:
    def __init__(self, params, allowed=TOOL_NAMES):
        self.params = params
        self.allowed = set(allowed)
        self.names = set()
        self.specs = []
        self.session = None
        self.stack = None

    async def __aenter__(self):
        self.stack = AsyncExitStack()
        try:
            streams = await self.stack.enter_async_context(stdio_client(self.params))
            session = ClientSession(streams[0], streams[1])
            self.session = await self.stack.enter_async_context(session)
            await self.session.initialize()
            listed = await self.session.list_tools()
        except BaseException:
            await self.stack.aclose()
            raise
        for tool in listed.tools:
            if tool.name not in self.allowed:
                continue
            self.names.add(tool.name)
            self.specs.append(make_spec(tool))
        return self

    async def __aexit__(self, kind, error, trace):
        await self.stack.aclose()
        return False

    async def call(self, name, arguments):
        if name not in self.names:
            return {"error": "UNKNOWN_TOOL", "message": "no such tool"}
        result = await self.session.call_tool(name, arguments)
        text = first_text(result)
        if result.is_error:
            return {"error": "TOOL_FAILED", "message": text[:MAX_ERROR_CHARS]}
        try:
            return json.loads(text)
        except ValueError:
            return {"error": "BAD_TOOL_OUTPUT", "message": "not JSON"}


def make_spec(tool):
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.description or "",
            "parameters": tool.input_schema,
        },
    }


def first_text(result):
    for part in result.content:
        if part.type == "text":
            return part.text
    return ""


def server_params(pr_event, db_rules, old_db=None, new_db=None):
    args = ["-I", "-m", "pr_behavior_diff.mcp_server", "--db-rules", db_rules]
    if pr_event is not None:
        args.extend(["--pr-event", pr_event])
    if old_db is not None:
        args.extend(["--old-db", old_db])
    if new_db is not None:
        args.extend(["--new-db", new_db])
    return StdioServerParameters(command=sys.executable, args=args)
