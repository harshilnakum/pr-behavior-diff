import argparse
import json
import os
import sys

from pr_behavior_diff import health, pr_context, publish, replay, report, review
from pr_behavior_diff.telemetry import setup_telemetry, stage

EXIT_OK = 0
EXIT_INFRA = 1
EXIT_BAD_INPUT = 2

ERROR_HEALTH = "an environment did not become healthy"
ERROR_REPLAY = "the replay could not finish"
ERROR_REPORT = "the difference report could not be built"
ERROR_REVIEW = "the review step failed"


class EventError(ValueError):
    pass


def read_event(path):
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as error:
        raise EventError("cannot read the event file") from error
    if not isinstance(data, dict):
        raise EventError("the event must be an object")
    pull = data.get("pull_request")
    if not isinstance(pull, dict):
        raise EventError("the event has no pull_request")
    head = pull.get("head")
    if not isinstance(head, dict):
        raise EventError("the event has no head")
    number = pull.get("number")
    sha = head.get("sha")
    if not isinstance(number, int) or not isinstance(sha, str) or sha == "":
        raise EventError("the event has no pull request number or head sha")
    return number, sha


def find_target(args, environ):
    if args.pr is not None and args.sha is not None:
        return args.pr, args.sha
    path = args.event
    if path is None:
        path = environ.get("GITHUB_EVENT_PATH")
    if path is None:
        raise EventError("give --pr and --sha, or --event")
    return read_event(path)


def build_parser():
    parser = argparse.ArgumentParser(prog="ci")
    parser.add_argument("--old", required=True)
    parser.add_argument("--new", required=True)
    parser.add_argument("--fixtures", required=True)
    parser.add_argument("--policy", required=True)
    parser.add_argument("--db-rules", required=True)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--old-db")
    parser.add_argument("--new-db")
    parser.add_argument("--rules")
    parser.add_argument("--repo")
    parser.add_argument("--pr", type=int)
    parser.add_argument("--sha")
    parser.add_argument("--event")
    parser.add_argument("--pr-event")
    parser.add_argument("--run-url")
    parser.add_argument("--health-timeout", type=float, default=60.0)
    parser.add_argument("--dry-run", action="store_true")
    return parser


def run_steps(args, paths, pr_number, environ):
    old_url = args.old.rstrip("/")
    new_url = args.new.rstrip("/")
    code = health.main(
        [old_url + "/health", new_url + "/health"]
        + ["--timeout", str(args.health_timeout)]
    )
    if code != 0:
        return ERROR_HEALTH
    replay_args = ["--old", old_url, "--new", new_url]
    replay_args += ["--fixtures", args.fixtures, "--out", paths["pairs"]]
    if replay.main(replay_args) != 0:
        return ERROR_REPLAY
    report_args = ["--pairs", paths["pairs"], "--out-dir", args.out_dir]
    if args.rules is not None:
        report_args += ["--rules", args.rules]
    if args.old_db is not None:
        report_args += ["--old-db", args.old_db, "--new-db", args.new_db]
        report_args += ["--db-rules", args.db_rules]
    if report.main(report_args) != 0:
        return ERROR_REPORT
    event_path = fetch_context(args, paths, pr_number, environ)
    review_args = ["--report", paths["report"], "--policy", args.policy]
    review_args += ["--db-rules", args.db_rules, "--out-dir", args.out_dir]
    if event_path is not None:
        review_args += ["--pr-event", event_path]
    if args.old_db is not None:
        review_args += ["--old-db", args.old_db, "--new-db", args.new_db]
    if review.main(review_args) != 0:
        return ERROR_REVIEW
    return None


def fetch_context(args, paths, pr_number, environ):
    if args.pr_event is not None:
        return args.pr_event
    if args.repo is None or environ.get("GITHUB_TOKEN", "") == "":
        return None
    context_args = ["--repo", args.repo, "--pr", str(pr_number)]
    context_args += ["--out", paths["context"]]
    code = pr_context.main(context_args, environ)
    if code != 0:
        print("continuing without the pull request text", file=sys.stderr)
        return None
    return paths["context"]


def publish_result(args, paths, pr_number, sha, error, environ):
    publish_args = ["--decision", paths["decision"], "--pr", str(pr_number)]
    publish_args += ["--repo", repo_name(args, environ), "--sha", sha]
    publish_args += ["--out-dir", paths["publish"]]
    if args.run_url is not None:
        publish_args += ["--run-url", args.run_url]
    summary = environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        publish_args += ["--summary-file", summary]
    if args.dry_run:
        publish_args.append("--dry-run")
    if error is not None:
        publish_args += ["--error", error]
    return publish.main(publish_args, environ)


def repo_name(args, environ):
    if args.repo is not None:
        return args.repo
    return environ.get("GITHUB_REPOSITORY", "unknown/unknown")


def read_verdict(paths):
    try:
        with open(paths["decision"], encoding="utf-8") as handle:
            return json.load(handle)["decision"]["verdict"]
    except (OSError, ValueError, KeyError, TypeError):
        return "ERROR"


def write_output(verdict, environ):
    path = environ.get("GITHUB_OUTPUT")
    if not path:
        return
    with open(path, "a", encoding="utf-8") as out:
        out.write("verdict=" + verdict + "\n")


def make_paths(out_dir):
    return {
        "pairs": os.path.join(out_dir, "replay-results.json"),
        "report": os.path.join(out_dir, "report.json"),
        "decision": os.path.join(out_dir, "decision.json"),
        "context": os.path.join(out_dir, "pr_event.json"),
        "publish": os.path.join(out_dir, "publish"),
    }


def main(argv=None, environ=None):
    if environ is None:
        environ = os.environ
    args = build_parser().parse_args(argv)
    if (args.old_db is None) != (args.new_db is None):
        print("use --old-db and --new-db together", file=sys.stderr)
        return EXIT_BAD_INPUT
    try:
        pr_number, sha = find_target(args, environ)
    except EventError as error:
        print(error, file=sys.stderr)
        return EXIT_BAD_INPUT
    os.makedirs(args.out_dir, exist_ok=True)
    paths = make_paths(args.out_dir)
    setup_telemetry()
    with stage("ci.run", {"pr": pr_number}) as span:
        error = run_steps(args, paths, pr_number, environ)
        code = publish_result(args, paths, pr_number, sha, error, environ)
        verdict = "ERROR"
        if error is None:
            verdict = read_verdict(paths)
        span.set_attribute("verdict", verdict)
        span.set_attribute("infra_error", error is not None)
    write_output(verdict, environ)
    print("verdict " + verdict)
    if error is not None:
        return EXIT_INFRA
    return code


if __name__ == "__main__":
    sys.exit(main())
