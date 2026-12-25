import argparse
import json
import os
import sys

from pydantic import BaseModel, Field
from sqlalchemy.exc import SQLAlchemyError

from pr_behavior_diff.db_diff import (
    db_rules_from_config,
    diff_tables,
    snapshot_tables,
)
from pr_behavior_diff.diff import diff_pairs, load_rules, pairs_from_rows
from pr_behavior_diff.models import DiffItem
from pr_behavior_diff.telemetry import setup_telemetry, stage

STATUS_NO_DIFF = "PASSED_NO_DIFF"
STATUS_DIFFS = "DIFFS_FOUND"
LAYERS = ("http", "postgres", "kafka")
MAX_TABLE_ROWS = 50
MAX_VALUE_CHARS = 60


class BehaviorDiffReport(BaseModel):
    status: str
    requests: int
    counts: dict[str, int]
    diffs: list[DiffItem] = Field(default_factory=list)
    llm_calls: int = 0


def build_report(request_count, items):
    counts = {}
    for layer in LAYERS:
        counts[layer] = 0
    for item in items:
        counts[item.layer] += 1
    status = STATUS_NO_DIFF
    if len(items) > 0:
        status = STATUS_DIFFS
    return BehaviorDiffReport(
        status=status,
        requests=request_count,
        counts=counts,
        diffs=list(items),
        llm_calls=0,
    )


def needs_review(report):
    return report.status == STATUS_DIFFS


def render_markdown(report):
    lines = []
    lines.append("# Behavior diff report")
    lines.append("")
    lines.append("Status: " + report.status)
    lines.append("")
    lines.append("Requests replayed: " + str(report.requests))
    lines.append("")
    lines.append("Differences: " + str(len(report.diffs)) + count_text(report))
    lines.append("")
    lines.append("LLM calls: " + str(report.llm_calls))
    if len(report.diffs) == 0:
        return "\n".join(lines) + "\n"
    lines.append("")
    lines.append("| ID | Layer | Target | Change | Old | New |")
    lines.append("| --- | --- | --- | --- | --- | --- |")
    for item in report.diffs[:MAX_TABLE_ROWS]:
        lines.append(table_row(item))
    extra = len(report.diffs) - MAX_TABLE_ROWS
    if extra > 0:
        lines.append("")
        lines.append(str(extra) + " more in report.json")
    return "\n".join(lines) + "\n"


def count_text(report):
    parts = []
    for layer in LAYERS:
        if report.counts.get(layer, 0) > 0:
            parts.append(layer + " " + str(report.counts[layer]))
    if len(parts) == 0:
        return ""
    return " (" + ", ".join(parts) + ")"


def table_row(item):
    cells = [
        item.diff_id,
        item.layer,
        item.target,
        item.change_type,
        value_text(item.old_value),
        value_text(item.new_value),
    ]
    for i in range(len(cells)):
        cells[i] = cells[i].replace("|", "\\|")
    return "| " + " | ".join(cells) + " |"


def value_text(value):
    if value is None:
        return "-"
    text = json.dumps(value, sort_keys=True)
    if len(text) > MAX_VALUE_CHARS:
        text = text[:MAX_VALUE_CHARS] + "..."
    return text


def write_report(report, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    json_path = os.path.join(out_dir, "report.json")
    markdown_path = os.path.join(out_dir, "report.md")
    with open(json_path, "w", encoding="utf-8") as handle:
        handle.write(report.model_dump_json(indent=2))
    with open(markdown_path, "w", encoding="utf-8") as handle:
        handle.write(render_markdown(report))
    return json_path, markdown_path


def collect_items(args):
    rules = load_rules(args.rules)
    with open(args.pairs, encoding="utf-8") as handle:
        rows = json.load(handle)
    pairs = pairs_from_rows(rows)
    items = diff_pairs(pairs, rules)
    if args.old_db is not None:
        with open(args.db_rules, encoding="utf-8") as handle:
            db_rules = db_rules_from_config(json.load(handle))
        old_tables = snapshot_tables(args.old_db, db_rules)
        new_tables = snapshot_tables(args.new_db, db_rules)
        items.extend(diff_tables(old_tables, new_tables, db_rules))
    return len(pairs), items


def main(argv=None):
    parser = argparse.ArgumentParser(prog="report")
    parser.add_argument("--pairs", required=True)
    parser.add_argument("--rules")
    parser.add_argument("--old-db")
    parser.add_argument("--new-db")
    parser.add_argument("--db-rules")
    parser.add_argument("--out-dir", required=True)
    args = parser.parse_args(argv)
    db_args = [args.old_db, args.new_db, args.db_rules]
    given = 0
    for value in db_args:
        if value is not None:
            given += 1
    if given not in (0, 3):
        print("use --old-db, --new-db and --db-rules together", file=sys.stderr)
        return 2
    setup_telemetry()
    with stage("ci.diff") as span:
        try:
            request_count, items = collect_items(args)
        except (OSError, ValueError, KeyError, TypeError, SQLAlchemyError) as error:
            print(error, file=sys.stderr)
            return 2
        span.set_attribute("requests", request_count)
        span.set_attribute("differences", len(items))
    report = build_report(request_count, items)
    write_report(report, args.out_dir)
    print(json.dumps({"status": report.status, "differences": len(items)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
