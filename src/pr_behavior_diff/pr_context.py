import argparse
import json
import os
import sys

from pr_behavior_diff.github import GitHubClient, GitHubError
from pr_behavior_diff.mcp_tools import PrEventError, read_pr_event

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_BAD_INPUT = 2


def build_context(client, pr_number):
    pull = client.get_pull_request(pr_number)
    title = pull.get("title")
    body = pull.get("body")
    files = client.list_pull_request_files(pr_number)
    return read_pr_event({"title": title, "body": body, "files": files})


def write_context(context, path):
    folder = os.path.dirname(path)
    if folder != "":
        os.makedirs(folder, exist_ok=True)
    with open(path, "w", encoding="utf-8") as out:
        json.dump(context, out, indent=2)
        out.write("\n")


def main(argv=None, environ=None, build_client=GitHubClient):
    if environ is None:
        environ = os.environ
    parser = argparse.ArgumentParser(prog="pr-context")
    parser.add_argument("--repo", required=True)
    parser.add_argument("--pr", required=True, type=int)
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    token = environ.get("GITHUB_TOKEN", "")
    try:
        client = build_client(token, args.repo)
    except GitHubError as error:
        print(error, file=sys.stderr)
        return EXIT_BAD_INPUT
    try:
        context = build_context(client, args.pr)
    except (GitHubError, PrEventError, ValueError, TypeError) as error:
        print("could not read the pull request: " + str(error), file=sys.stderr)
        return EXIT_FAILED
    finally:
        client.close()
    write_context(context, args.out)
    print("pull request " + str(args.pr) + ": " + str(len(context["files"])) + " files")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
