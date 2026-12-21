import asyncio
import json
import sys
from pathlib import Path

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from pr_behavior_diff.mcp_server import TOOL_NAMES, build_server, main
from pr_behavior_diff.mcp_tools import ToolBox, load_pr_event

ROOT = Path(__file__).parent.parent
DATA = ROOT / "tests" / "data" / "pr_event.json"
RULES = ROOT / "env" / "db_rules.json"


def server_command():
    return StdioServerParameters(
        command=sys.executable,
        args=[
            "-I",
            "-m",
            "pr_behavior_diff.mcp_server",
            "--pr-event",
            str(DATA),
            "--db-rules",
            str(RULES),
        ],
        cwd=str(ROOT),
    )


async def run_session(work):
    async with stdio_client(server_command()) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            return await work(session)


def result_data(result):
    for part in result.content:
        if part.type == "text":
            return json.loads(part.text)
    raise AssertionError("no text in the tool result")


def test_server_offers_exactly_the_three_read_only_tools():
    async def work(session):
        listed = await session.list_tools()
        return listed.tools

    tools = asyncio.run(run_session(work))
    names = []
    for tool in tools:
        names.append(tool.name)
        assert tool.annotations.read_only_hint is True
        assert tool.annotations.destructive_hint is False
    assert sorted(names) == sorted(TOOL_NAMES)


def test_no_tool_name_suggests_a_write():
    for name in TOOL_NAMES:
        for word in ("post", "write", "comment", "push", "delete", "merge"):
            assert word not in name


def test_pr_context_works_over_the_protocol():
    async def work(session):
        return await session.call_tool("git_get_pr_context", {})

    data = result_data(asyncio.run(run_session(work)))
    assert data["total_files"] == 3
    assert "Round refund amounts" in data["title"]


def test_file_diff_works_over_the_protocol():
    async def work(session):
        return await session.call_tool(
            "git_get_file_diff", {"path": "sample_service/app.py"}
        )

    data = result_data(asyncio.run(run_session(work)))
    assert "0.99" in data["patch"]


def test_a_bad_path_comes_back_as_a_tool_result_not_a_crash():
    async def work(session):
        first = await session.call_tool(
            "git_get_file_diff", {"path": "../../etc/passwd"}
        )
        second = await session.call_tool("git_get_pr_context", {})
        return first, second

    first, second = asyncio.run(run_session(work))
    assert result_data(first)["error"] == "PATH_NOT_IN_PR"
    assert result_data(second)["total_files"] == 3


def test_unmonitored_table_is_refused_over_the_protocol():
    async def work(session):
        return await session.call_tool("db_inspect_schema", {"table": "users"})

    data = result_data(asyncio.run(run_session(work)))
    assert data["error"] == "TABLE_NOT_FOUND"


def test_build_server_registers_the_same_names_in_process():
    toolbox = ToolBox(load_pr_event(DATA), {})
    server = build_server(toolbox)
    tools = asyncio.run(server.list_tools())
    names = []
    for tool in tools:
        names.append(tool.name)
    assert sorted(names) == sorted(TOOL_NAMES)


def test_missing_rules_file_exits_two(tmp_path, capsys):
    code = main(["--db-rules", str(tmp_path / "none.json")])
    assert code == 2
    assert "none.json" in capsys.readouterr().err


def test_bad_pr_event_exits_two(tmp_path, capsys):
    bad = tmp_path / "bad.json"
    bad.write_text("[]")
    code = main(["--pr-event", str(bad), "--db-rules", str(RULES)])
    assert code == 2
