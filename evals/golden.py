import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile

from pydantic import BaseModel

from evals.catalogue import BUCKETS, TARGET_FILE
from pr_behavior_diff import ci
from pr_behavior_diff.health import wait_for_health

SUITE_DIR = os.path.join("evals", "pr_suite")
SERVICE_DIR = "sample_service"
START_TIMEOUT = 20.0


class GoldenError(ValueError):
    pass


class GoldenPr(BaseModel):
    id: str
    bucket: str
    title: str
    body: str
    note: str
    patch: str
    should_block: bool


def load_manifest(suite_dir=SUITE_DIR):
    path = os.path.join(suite_dir, "manifest.jsonl")
    rows = []
    seen = set()
    with open(path, encoding="utf-8") as handle:
        for number, line in enumerate(handle, start=1):
            if line.strip() == "":
                continue
            try:
                row = GoldenPr.model_validate_json(line)
            except ValueError as error:
                raise GoldenError("line " + str(number) + ": bad row") from error
            check_row(row, suite_dir, seen)
            seen.add(row.id)
            rows.append(row)
    return rows


def check_row(row, suite_dir, seen):
    if row.bucket not in BUCKETS:
        raise GoldenError(row.id + ": unknown bucket " + row.bucket)
    if row.id in seen:
        raise GoldenError("duplicate id " + row.id)
    if not os.path.exists(os.path.join(suite_dir, row.patch)):
        raise GoldenError(row.id + ": patch file is missing")


def read_patch(row, suite_dir=SUITE_DIR):
    with open(os.path.join(suite_dir, row.patch), encoding="utf-8") as handle:
        return handle.read()


def patch_to_context(row, suite_dir=SUITE_DIR):
    text = read_patch(row, suite_dir)
    hunk = []
    additions = 0
    deletions = 0
    for line in text.splitlines():
        if line.startswith("--- ") or line.startswith("+++ "):
            continue
        hunk.append(line)
        if line.startswith("+"):
            additions += 1
        if line.startswith("-"):
            deletions += 1
    file_item = {
        "filename": TARGET_FILE,
        "status": "modified",
        "additions": additions,
        "deletions": deletions,
        "patch": "\n".join(hunk) + "\n",
    }
    return {"title": row.title, "body": row.body, "files": [file_item]}


def copy_service(dest):
    target = os.path.join(dest, SERVICE_DIR)
    shutil.copytree(SERVICE_DIR, target, ignore=shutil.ignore_patterns("__pycache__"))


def apply_patch(row, dest, suite_dir=SUITE_DIR):
    patch_path = os.path.abspath(os.path.join(suite_dir, row.patch))
    done = subprocess.run(
        ["git", "apply", "-p1", patch_path],
        cwd=dest,
        capture_output=True,
        text=True,
    )
    if done.returncode != 0:
        raise GoldenError(row.id + ": patch does not apply: " + done.stderr[:200])


def free_port():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


class Service:
    def __init__(self, directory, db_url):
        self.port = free_port()
        self.url = "http://127.0.0.1:" + str(self.port)
        env = dict(os.environ)
        env["DATABASE_URL"] = db_url
        command = [sys.executable, "-m", "uvicorn", "sample_service.main:app"]
        command += ["--port", str(self.port), "--log-level", "error"]
        self.process = subprocess.Popen(
            command,
            cwd=directory,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def wait(self):
        wait_for_health(self.url + "/health", timeout=START_TIMEOUT, interval=0.2)

    def stop(self):
        self.process.terminate()
        try:
            self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()


def read_json(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def run_gate(row, work_dir, suite_dir=SUITE_DIR, with_text=False):
    old_dir = os.path.join(work_dir, "old")
    new_dir = os.path.join(work_dir, "new")
    os.makedirs(old_dir)
    os.makedirs(new_dir)
    copy_service(old_dir)
    copy_service(new_dir)
    apply_patch(row, new_dir, suite_dir)
    old_db = "sqlite:///" + os.path.join(work_dir, "old.db")
    new_db = "sqlite:///" + os.path.join(work_dir, "new.db")
    services = [Service(old_dir, old_db), Service(new_dir, new_db)]
    out_dir = os.path.join(work_dir, "out")
    try:
        for service in services:
            service.wait()
        args = ["--old", services[0].url, "--new", services[1].url]
        args += ["--fixtures", "fixtures/requests.jsonl"]
        args += ["--policy", "env/policy.json", "--db-rules", "env/db_rules.json"]
        args += ["--old-db", old_db, "--new-db", new_db, "--out-dir", out_dir]
        args += ["--repo", "o/r", "--pr", "1", "--sha", "deadbeef", "--dry-run"]
        if with_text:
            event_path = os.path.join(work_dir, "pr_event.json")
            write_json(event_path, patch_to_context(row, suite_dir))
            args += ["--pr-event", event_path]
        code = ci.main(args, {})
    finally:
        for service in services:
            service.stop()
    if code != 0:
        raise GoldenError(row.id + ": the run ended with code " + str(code))
    return out_dir


def write_json(path, data):
    with open(path, "w", encoding="utf-8") as out:
        json.dump(data, out)


def observe(row, work_dir, suite_dir=SUITE_DIR):
    out_dir = run_gate(row, work_dir, suite_dir)
    report = read_json(os.path.join(out_dir, "report.json"))
    decision = read_json(os.path.join(out_dir, "decision.json"))
    return {
        "diffs": len(report["diffs"]),
        "counts": report["counts"],
        "verdict": decision["decision"]["verdict"],
        "targets": sorted_targets(report["diffs"]),
    }


def sorted_targets(diffs):
    targets = []
    for diff in diffs:
        targets.append(diff["layer"] + " " + diff["target"])
    return sorted(targets)


def observe_all(rows, suite_dir=SUITE_DIR):
    results = {}
    for row in rows:
        work_dir = tempfile.mkdtemp(prefix="golden-")
        try:
            results[row.id] = observe(row, work_dir, suite_dir)
        finally:
            shutil.rmtree(work_dir, ignore_errors=True)
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(prog="golden")
    parser.add_argument("--suite", default=SUITE_DIR)
    parser.add_argument("--write-expected", action="store_true")
    args = parser.parse_args(argv)
    try:
        rows = load_manifest(args.suite)
        results = observe_all(rows, args.suite)
    except (OSError, GoldenError) as error:
        print(error, file=sys.stderr)
        return 2
    for pr_id, result in results.items():
        print(pr_id + " diffs=" + str(result["diffs"]) + " " + result["verdict"])
    if args.write_expected:
        path = os.path.join(args.suite, "expected.json")
        with open(path, "w", encoding="utf-8") as out:
            json.dump(results, out, indent=2, sort_keys=True)
            out.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
