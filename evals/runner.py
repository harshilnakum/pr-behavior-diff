import argparse
import json
import os
import shutil
import sys
import tempfile
import time

from evals import golden
from evals.score import cost_summary, score

LLM_NAMES = ["LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL"]
MODES = ["rules", "model"]


class RunnerError(ValueError):
    pass


def llm_ready():
    for name in LLM_NAMES:
        if os.environ.get(name, "") == "":
            return False
    return True


class NoModel:
    def __enter__(self):
        self.saved = {}
        for name in LLM_NAMES:
            if name in os.environ:
                self.saved[name] = os.environ.pop(name)
        return self

    def __exit__(self, kind, error, trace):
        for name, value in self.saved.items():
            os.environ[name] = value
        return False


def read_decision(out_dir):
    path = os.path.join(out_dir, "decision.json")
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    agent = data.get("agent")
    tokens = 0
    seconds = 0.0
    status = "NO_AGENT"
    if agent is not None:
        tokens = agent["tokens"]
        seconds = agent["seconds"]
        status = agent["status"]
    return {
        "verdict": data["decision"]["verdict"],
        "tokens": tokens,
        "seconds": seconds,
        "llm_calls": data["llm_calls"],
        "agent_status": status,
    }


def run_one(row, mode, suite_dir):
    work_dir = tempfile.mkdtemp(prefix="eval-")
    started = time.monotonic()
    try:
        if mode == "rules":
            with NoModel():
                out_dir = golden.run_gate(row, work_dir, suite_dir, True)
        else:
            out_dir = golden.run_gate(row, work_dir, suite_dir, True)
        result = read_decision(out_dir)
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)
    result["wall_seconds"] = round(time.monotonic() - started, 3)
    return result


def run_all(rows, mode, suite_dir):
    results = {}
    for row in rows:
        results[row.id] = run_one(row, mode, suite_dir)
    return results


def pick_rows(rows, only):
    if only is None:
        return rows
    wanted = set(only)
    chosen = []
    for row in rows:
        if row.id in wanted:
            chosen.append(row)
    found = set()
    for row in chosen:
        found.add(row.id)
    missing = sorted(wanted - found)
    if len(missing) > 0:
        raise RunnerError("unknown pull request " + missing[0])
    return chosen


def build_summary(rows, results, mode, price):
    verdicts = {}
    costs = {}
    for pr_id, result in results.items():
        verdicts[pr_id] = result["verdict"]
        costs[pr_id] = result
    summary = {
        "mode": mode,
        "model": os.environ.get("LLM_MODEL", ""),
        "results": results,
        "score": score(rows, verdicts),
        "cost": cost_summary(costs, price),
    }
    if mode == "rules":
        summary["model"] = ""
    return summary


def show(value):
    if value is None:
        return "n/a"
    return str(value)


def render_markdown(summary):
    counts = summary["score"]["counts"]
    rates = summary["score"]["rates"]
    cost = summary["cost"]
    lines = []
    lines.append("Mode: " + summary["mode"])
    if summary["model"] != "":
        lines.append("")
        lines.append("Model: " + summary["model"])
    lines.append("")
    lines.append("| | blocked | not blocked |")
    lines.append("| --- | --- | --- |")
    lines.append(
        "| should block | " + str(counts["tp"]) + " | " + str(counts["fn"]) + " |"
    )
    lines.append(
        "| should not block | " + str(counts["fp"]) + " | " + str(counts["tn"]) + " |"
    )
    lines.append("")
    lines.append("| precision | recall | F1 | false positive rate |")
    lines.append("| --- | --- | --- | --- |")
    row = "| " + show(rates["precision"]) + " | " + show(rates["recall"])
    row += " | " + show(rates["f1"]) + " | " + show(rates["false_positive_rate"]) + " |"
    lines.append(row)
    lines.append("")
    lines.append(
        "| pull requests | total tokens | mean tokens | p50 s | p95 s | model calls |"
    )
    lines.append("| --- | --- | --- | --- | --- | --- |")
    row = "| " + str(cost["prs"]) + " | " + str(cost["total_tokens"])
    row += " | " + show(cost["mean_tokens"]) + " | " + show(cost["p50_seconds"])
    row += (
        " | " + show(cost["p95_seconds"]) + " | " + str(cost["total_llm_calls"]) + " |"
    )
    lines.append(row)
    wrong = summary["score"]["misses"]
    if len(wrong) > 0:
        lines.append("")
        lines.append("| pull request | mistake | verdict |")
        lines.append("| --- | --- | --- |")
        for item in wrong:
            lines.append(
                "| "
                + item["id"]
                + " | "
                + item["kind"]
                + " | "
                + item["verdict"]
                + " |"
            )
    return "\n".join(lines) + "\n"


def write_outputs(summary, json_path, md_path):
    if json_path is not None:
        with open(json_path, "w", encoding="utf-8") as out:
            json.dump(summary, out, indent=2, sort_keys=True)
            out.write("\n")
    if md_path is not None:
        with open(md_path, "w", encoding="utf-8") as out:
            out.write(render_markdown(summary))


def main(argv=None):
    parser = argparse.ArgumentParser(prog="runner")
    parser.add_argument("--mode", choices=MODES, default="rules")
    parser.add_argument("--suite", default=golden.SUITE_DIR)
    parser.add_argument("--only", action="append")
    parser.add_argument("--price", type=float, default=0.0)
    parser.add_argument("--json")
    parser.add_argument("--md")
    args = parser.parse_args(argv)
    if args.mode == "model" and not llm_ready():
        print(
            "set LLM_BASE_URL, LLM_API_KEY and LLM_MODEL for model mode",
            file=sys.stderr,
        )
        return 2
    try:
        rows = pick_rows(golden.load_manifest(args.suite), args.only)
        results = run_all(rows, args.mode, args.suite)
    except (OSError, golden.GoldenError, RunnerError) as error:
        print(error, file=sys.stderr)
        return 2
    summary = build_summary(rows, results, args.mode, args.price)
    write_outputs(summary, args.json, args.md)
    print(render_markdown(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
