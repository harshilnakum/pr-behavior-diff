import argparse
import json
import sys

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from pr_behavior_diff.db_diff import DbRulesError, db_rules_from_config
from pr_behavior_diff.mcp_tools import PrEventError, ToolBox, load_pr_event

SERVER_NAME = "behavior-diff-tools"
TOOL_NAMES = ("git_get_pr_context", "git_get_file_diff", "db_inspect_schema")
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False)


def build_server(toolbox):
    server = MCPServer(SERVER_NAME)

    @server.tool(annotations=READ_ONLY)
    def git_get_pr_context() -> dict:
        """Title, description and changed file list of the pull request."""
        return toolbox.git_get_pr_context()

    @server.tool(annotations=READ_ONLY)
    def git_get_file_diff(path: str, offset: int = 0) -> dict:
        """The diff of one changed file, 3000 characters at a time."""
        return toolbox.git_get_file_diff(path, offset)

    @server.tool(annotations=READ_ONLY)
    def db_inspect_schema(table: str) -> dict:
        """Columns and row counts of a monitored table in both databases."""
        return toolbox.db_inspect_schema(table)

    return server


def main(argv=None):
    parser = argparse.ArgumentParser(prog="mcp_server")
    parser.add_argument("--pr-event")
    parser.add_argument("--db-rules", required=True)
    parser.add_argument("--old-db")
    parser.add_argument("--new-db")
    args = parser.parse_args(argv)
    try:
        pr_event = None
        if args.pr_event is not None:
            pr_event = load_pr_event(args.pr_event)
        with open(args.db_rules, encoding="utf-8") as handle:
            db_rules = db_rules_from_config(json.load(handle))
    except (OSError, ValueError, PrEventError, DbRulesError) as error:
        print(error, file=sys.stderr)
        return 2
    toolbox = ToolBox(pr_event, db_rules, args.old_db, args.new_db)
    build_server(toolbox).run("stdio")
    return 0


if __name__ == "__main__":
    sys.exit(main())
