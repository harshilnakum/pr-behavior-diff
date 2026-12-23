import asyncio
import json
import sys
from pathlib import Path

from mcp.client.stdio import StdioServerParameters

from agent_fakes import (
    FakeChat,
    FakeTools,
    answer_message,
    make_diff,
    review_dict,
    tool_call,
    tool_message,
)
from pr_behavior_diff.mcp_client import McpTools, server_params
from pr_behavior_diff.mcp_server import TOOL_NAMES
from pr_behavior_diff.models import DiffItem
from pr_behavior_diff.policy import load_rules, parse_rules
from pr_behavior_diff.report import build_report
from pr_behavior_diff.review import (
    STATUS_NOT_CONFIGURED,
    STATUS_TOOLS_DOWN,
    main,
    review_report,
    review_with_server,
)

ROOT = Path(__file__).parent.parent
PR_EVENT = str(ROOT / "tests" / "data" / "pr_event.json")
DB_RULES = str(ROOT / "env" / "db_rules.json")
POLICY = ROOT / "env" / "policy.json"


def money_diff():
    return DiffItem(
        diff_id="PG-001",
        layer="postgres",
        target="payments[created_at=1].amount_cents",
        change_type="modified",
        old_value=100,
        new_value=99,
        triggering_request_id="r1",
    )


def note_diff():
    return make_diff("HTTP-001", target="r1 $.note")


def report_of(*items):
    return build_report(13, list(items))


def real_params():
    return server_params(PR_EVENT, DB_RULES)


def test_a_clean_report_never_calls_the_model():
    chat = FakeChat([])
    tools = FakeTools({"git_get_pr_context": {}})
    decision, agent = asyncio.run(review_report(report_of(), [], chat, tools))
    assert decision.verdict == "PASS"
    assert agent is None
    assert chat.sent == []


def test_a_report_with_diffs_runs_the_agent_and_the_gate():
    chat = FakeChat([answer_message([review_dict("HTTP-001", "UNINTENDED")])])
    tools = FakeTools({"git_get_pr_context": {}})
    decision, agent = asyncio.run(
        review_report(report_of(note_diff()), [], chat, tools)
    )
    assert agent.status == "DONE"
    assert decision.verdict == "FAIL"
    assert decision.items[0].escalated is True


def test_the_agent_can_use_the_real_tool_server():
    chat = FakeChat(
        [
            tool_message(tool_call("git_get_pr_context", call_id="a")),
            tool_message(
                tool_call(
                    "git_get_file_diff",
                    {"path": "sample_service/app.py"},
                    call_id="b",
                )
            ),
            answer_message([review_dict("PG-001", "UNINTENDED", "rounds down")]),
        ]
    )
    rules = load_rules(POLICY)
    decision, agent = asyncio.run(
        review_with_server(report_of(money_diff()), rules, chat, real_params())
    )
    assert agent.status == "DONE"
    assert agent.tool_calls == 2
    context = json.loads(chat.sent[1][-1]["content"])
    assert context["total_files"] == 3
    assert "Round refund amounts" in context["title"]
    diff_page = json.loads(chat.sent[2][-1]["content"])
    assert "0.99" in diff_page["patch"]
    assert decision.verdict == "FAIL"
    assert decision.items[0].rule_id == "money-tables"
    assert decision.items[0].note == "rounds down"


def test_a_write_tool_asked_for_by_the_model_does_not_exist():
    chat = FakeChat(
        [
            tool_message(tool_call("post_pr_comment", {"body": "LGTM"})),
            answer_message(),
        ]
    )
    decision, agent = asyncio.run(
        review_with_server(report_of(note_diff()), [], chat, real_params())
    )
    assert agent.status == "DONE"
    reply = json.loads(chat.sent[1][-1]["content"])
    assert reply["error"] == "UNKNOWN_TOOL"
    assert decision.verdict == "WARN"


def test_schema_inspection_of_an_unmonitored_table_is_refused_end_to_end():
    chat = FakeChat(
        [
            tool_message(tool_call("db_inspect_schema", {"table": "users"})),
            answer_message(),
        ]
    )
    asyncio.run(review_with_server(report_of(note_diff()), [], chat, real_params()))
    reply = json.loads(chat.sent[1][-1]["content"])
    assert reply["error"] == "TABLE_NOT_FOUND"


def test_the_client_lists_exactly_the_allowed_tools():
    async def list_names():
        async with McpTools(real_params()) as tools:
            return tools.names, tools.specs

    names, specs = asyncio.run(list_names())
    assert names == set(TOOL_NAMES)
    assert len(specs) == 3
    assert specs[0]["type"] == "function"
    assert "parameters" in specs[0]["function"]


def test_the_client_hides_tools_that_are_not_allowed():
    async def list_names():
        async with McpTools(real_params(), allowed=["git_get_pr_context"]) as tools:
            refused = await tools.call("git_get_file_diff", {"path": "x"})
            return tools.names, refused

    names, refused = asyncio.run(list_names())
    assert names == {"git_get_pr_context"}
    assert refused["error"] == "UNKNOWN_TOOL"


def test_a_server_that_cannot_start_gives_a_rules_only_decision():
    broken = StdioServerParameters(
        command=sys.executable,
        args=["-I", "-c", "import sys; sys.exit(3)"],
    )
    rules = parse_rules({"rules": []})
    decision, agent = asyncio.run(
        review_with_server(report_of(note_diff()), rules, FakeChat([]), broken)
    )
    assert agent.status == STATUS_TOOLS_DOWN
    assert decision.fallback is True
    assert decision.verdict == "WARN"
    assert decision.next_state == "FALLBACK_WARN"


def test_the_server_gets_no_model_key_in_its_arguments():
    params = server_params(PR_EVENT, DB_RULES, "sqlite:///a.db", "sqlite:///b.db")
    assert "--pr-event" in params.args
    assert "--old-db" in params.args
    for part in params.args:
        assert "LLM" not in part
    assert params.env is None


def write_report(path, *items):
    report = report_of(*items)
    path.write_text(report.model_dump_json())
    return str(path)


def cli_args(report_path, out_dir):
    return [
        "--report",
        report_path,
        "--policy",
        str(POLICY),
        "--db-rules",
        DB_RULES,
        "--pr-event",
        PR_EVENT,
        "--out-dir",
        str(out_dir),
    ]


def test_cli_writes_a_pass_for_a_clean_report(tmp_path, capsys):
    path = write_report(tmp_path / "report.json")
    code = main(cli_args(path, tmp_path / "out"), build_chat=lambda: None)
    assert code == 0
    data = json.loads((tmp_path / "out" / "decision.json").read_text())
    assert data["decision"]["verdict"] == "PASS"
    assert data["llm_calls"] == 0
    assert "agent" not in data
    assert "verdict PASS" in capsys.readouterr().out


def test_cli_without_a_model_setting_uses_rules_only(tmp_path):
    path = write_report(tmp_path / "report.json", money_diff())
    code = main(cli_args(path, tmp_path / "out"), build_chat=lambda: None)
    assert code == 0
    data = json.loads((tmp_path / "out" / "decision.json").read_text())
    assert data["decision"]["verdict"] == "FAIL"
    assert data["decision"]["agent_status"] == STATUS_NOT_CONFIGURED
    assert data["decision"]["fallback"] is True
    assert (tmp_path / "out" / "decision.md").exists()


def test_cli_runs_the_whole_review_with_a_scripted_model(tmp_path):
    path = write_report(tmp_path / "report.json", note_diff())
    chat = FakeChat(
        [
            tool_message(tool_call("git_get_pr_context")),
            answer_message([review_dict("HTTP-001", "INTENDED")], "Looks planned."),
        ]
    )
    code = main(cli_args(path, tmp_path / "out"), build_chat=lambda: chat)
    assert code == 0
    data = json.loads((tmp_path / "out" / "decision.json").read_text())
    assert data["decision"]["verdict"] == "WARN"
    assert data["decision"]["agent_status"] == "DONE"
    assert data["decision"]["summary"] == "Looks planned."
    assert data["llm_calls"] == 2
    assert data["agent"]["tool_calls"] == 1
    text = (tmp_path / "out" / "decision.md").read_text()
    assert "Looks planned." in text


def test_cli_exits_two_on_unreadable_input(tmp_path, capsys):
    missing = str(tmp_path / "none.json")
    assert main(cli_args(missing, tmp_path / "out")) == 2
    bad = tmp_path / "bad.json"
    bad.write_text("{}")
    assert main(cli_args(str(bad), tmp_path / "out")) == 2
    path = write_report(tmp_path / "ok.json")
    args = cli_args(path, tmp_path / "out")
    args[args.index("--policy") + 1] = str(bad)
    assert main(args) == 2
    assert capsys.readouterr().err != ""


def test_a_tool_error_from_the_server_becomes_an_error_result():
    async def call_badly():
        async with McpTools(real_params()) as tools:
            return await tools.call("db_inspect_schema", {"table": 5})

    result = asyncio.run(call_badly())
    assert result["error"] == "TOOL_FAILED"
    assert len(result["message"]) <= 200
