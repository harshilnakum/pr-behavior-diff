import argparse
import asyncio
import json
import os
import sys

from pydantic import ValidationError

from pr_behavior_diff.agent import Budgets, run_agent
from pr_behavior_diff.chat import ChatClient, endpoint_from_env
from pr_behavior_diff.mcp_client import McpTools, server_params
from pr_behavior_diff.models import AgentResult
from pr_behavior_diff.policy import PolicyError, decide, load_rules, render_decision
from pr_behavior_diff.report import BehaviorDiffReport
from pr_behavior_diff.telemetry import setup_telemetry

STATUS_TOOLS_DOWN = "TOOLS_UNAVAILABLE"
STATUS_NOT_CONFIGURED = "NOT_CONFIGURED"


async def review_report(report, rules, chat, tools, budgets=None):
    agent = None
    if len(report.diffs) > 0:
        agent = await run_agent(chat, tools, report.diffs, budgets)
    return decide(report.diffs, rules, agent), agent


async def review_with_server(report, rules, chat, params, budgets=None):
    if len(report.diffs) == 0:
        return decide([], rules), None
    try:
        async with McpTools(params) as tools:
            return await review_report(report, rules, chat, tools, budgets)
    except Exception as error:
        broken = AgentResult(status=STATUS_TOOLS_DOWN, error=type(error).__name__)
        return decide(report.diffs, rules, broken), broken


def write_outputs(decision, agent, llm_calls, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    data = {"decision": decision.model_dump(), "llm_calls": llm_calls}
    if agent is not None:
        data["agent"] = agent.model_dump()
    with open(os.path.join(out_dir, "decision.json"), "w", encoding="utf-8") as out:
        json.dump(data, out, indent=2)
        out.write("\n")
    path = os.path.join(out_dir, "decision.md")
    with open(path, "w", encoding="utf-8") as out:
        out.write(render_decision(decision))


def make_chat():
    endpoint = endpoint_from_env()
    if endpoint is None:
        return None
    return ChatClient(endpoint)


def main(argv=None, build_chat=make_chat):
    parser = argparse.ArgumentParser(prog="review")
    parser.add_argument("--report", required=True)
    parser.add_argument("--policy", required=True)
    parser.add_argument("--db-rules", required=True)
    parser.add_argument("--pr-event")
    parser.add_argument("--old-db")
    parser.add_argument("--new-db")
    parser.add_argument("--out-dir", required=True)
    args = parser.parse_args(argv)
    try:
        with open(args.report, encoding="utf-8") as handle:
            report = BehaviorDiffReport.model_validate_json(handle.read())
        rules = load_rules(args.policy)
    except (OSError, ValueError, ValidationError, PolicyError) as error:
        print(error, file=sys.stderr)
        return 2
    setup_telemetry()
    chat = build_chat()
    params = server_params(args.pr_event, args.db_rules, args.old_db, args.new_db)
    if chat is None and len(report.diffs) > 0:
        missing = AgentResult(status=STATUS_NOT_CONFIGURED)
        decision, agent = decide(report.diffs, rules, missing), missing
    else:
        decision, agent = asyncio.run(
            review_with_server(report, rules, chat, params, Budgets())
        )
    llm_calls = 0
    if agent is not None:
        llm_calls = agent.turns
    write_outputs(decision, agent, llm_calls, args.out_dir)
    print("verdict " + decision.verdict + " (" + decision.agent_status + ")")
    return 0


if __name__ == "__main__":
    sys.exit(main())
