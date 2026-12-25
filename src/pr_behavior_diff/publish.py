import argparse
import json
import os
import sys

from pydantic import ValidationError

from pr_behavior_diff.comment import pick_status, render_comment
from pr_behavior_diff.github import BOT_LOGIN, GitHubClient, GitHubError
from pr_behavior_diff.policy import Decision
from pr_behavior_diff.telemetry import setup_telemetry, stage

EXIT_OK = 0
EXIT_PUBLISH_FAILED = 1
EXIT_BAD_INPUT = 2


def load_decision(path):
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        return Decision.model_validate(data["decision"]), None
    except (OSError, ValueError, KeyError, TypeError, ValidationError) as error:
        return None, "decision file unreadable: " + type(error).__name__


def publish(client, args, decision, error):
    result = {"status": None, "comment": None}
    body = render_comment(decision, args.sha, args.run_url, error)
    state, text = pick_status(decision, error)
    result["state"] = state
    result["description"] = text
    result["body"] = body
    if client is None:
        result["status"] = "skipped"
        result["comment"] = "skipped"
        return result
    try:
        client.set_status(args.sha, state, text, args.run_url)
        result["status"] = "set"
    except GitHubError as problem:
        result["status"] = "failed: " + str(problem)
    try:
        action, comment_id = client.upsert_comment(args.pr, body, args.author)
        result["comment"] = action + " " + str(comment_id)
    except GitHubError as problem:
        result["comment"] = "failed: " + str(problem)
    return result


def write_files(result, out_dir, summary_file):
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "comment.md"), "w", encoding="utf-8") as out:
        out.write(result["body"])
    saved = {
        "state": result["state"],
        "description": result["description"],
        "status": result["status"],
        "comment": result["comment"],
    }
    with open(os.path.join(out_dir, "publish.json"), "w", encoding="utf-8") as out:
        json.dump(saved, out, indent=2)
        out.write("\n")
    if summary_file is not None:
        try:
            with open(summary_file, "a", encoding="utf-8") as out:
                out.write(result["body"])
        except OSError:
            print("could not write the job summary", file=sys.stderr)


def make_client(repo, token, dry_run):
    if dry_run:
        return None
    return GitHubClient(token, repo)


def main(argv=None, environ=None, build_client=make_client):
    if environ is None:
        environ = os.environ
    parser = argparse.ArgumentParser(prog="publish")
    parser.add_argument("--decision", required=True)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--pr", required=True, type=int)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--run-url")
    parser.add_argument("--summary-file")
    parser.add_argument("--author", default=BOT_LOGIN)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--error")
    args = parser.parse_args(argv)
    decision = None
    error = args.error
    if error is None:
        decision, error = load_decision(args.decision)
    token = environ.get("GITHUB_TOKEN")
    dry_run = args.dry_run or token is None or token == ""
    if dry_run and not args.dry_run:
        print("no GITHUB_TOKEN, nothing will be posted", file=sys.stderr)
    try:
        client = build_client(args.repo, token, dry_run)
    except GitHubError as problem:
        print(problem, file=sys.stderr)
        return EXIT_BAD_INPUT
    setup_telemetry()
    try:
        with stage("ci.publish", {"dry_run": dry_run}) as span:
            result = publish(client, args, decision, error)
            span.set_attribute("status_result", str(result["status"])[:20])
    finally:
        if client is not None:
            client.close()
    write_files(result, args.out_dir, args.summary_file)
    print("status " + str(result["status"]) + ", comment " + str(result["comment"]))
    if str(result["status"]).startswith("failed"):
        return EXIT_PUBLISH_FAILED
    if error is not None:
        return EXIT_PUBLISH_FAILED
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
