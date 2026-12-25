import argparse
import http.client
import json
import sys
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass

from pr_behavior_diff.clock import DEFAULT_START, VirtualClock
from pr_behavior_diff.fixtures import FixtureError, load_fixtures
from pr_behavior_diff.jsonpath import PathError, extract
from pr_behavior_diff.telemetry import setup_telemetry, stage
from pr_behavior_diff.template import MissingVariable, fill

DEFAULT_TIMEOUT_MS = 5000
TIMESTAMP_HEADER = "X-Test-Timestamp"


@dataclass
class HttpResult:
    request_id: str
    method: str
    path: str
    status: int
    body: object
    latency_ms: float
    error: str = ""


@dataclass
class PairResult:
    request_id: str
    old: HttpResult
    new: HttpResult


def replay_environment(
    base_url,
    fixtures,
    start=DEFAULT_START,
    timeout_ms=DEFAULT_TIMEOUT_MS,
    send=None,
    timer=time.monotonic,
):
    if send is None:
        send = http_send
    clock = VirtualClock(start)
    variables = {}
    results = []
    for fixture in fixtures:
        result = run_fixture(
            base_url, fixture, clock, variables, timeout_ms, send, timer
        )
        results.append(result)
        save_variables(fixture, result, variables)
        clock.advance(fixture.advance_seconds)
    return results


def replay_pair(old_url, new_url, fixtures, **kwargs):
    old_results = replay_environment(old_url, fixtures, **kwargs)
    new_results = replay_environment(new_url, fixtures, **kwargs)
    pairs = []
    for i in range(len(fixtures)):
        pair = PairResult(fixtures[i].request_id, old_results[i], new_results[i])
        pairs.append(pair)
    return pairs


def run_fixture(base_url, fixture, clock, variables, timeout_ms, send, timer):
    try:
        path = fill(fixture.path, variables)
        headers = fill(fixture.headers, variables)
        body = fill(fixture.body, variables)
    except MissingVariable as error:
        message = "missing variable " + str(error)
        return HttpResult(
            fixture.request_id, fixture.method, fixture.path, 0, None, 0.0, message
        )
    headers[TIMESTAMP_HEADER] = clock.stamp()
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers.setdefault("Content-Type", "application/json")
    started = timer()
    try:
        status, text = send(
            fixture.method, base_url + path, headers, data, timeout_ms / 1000.0
        )
    except (OSError, http.client.HTTPException) as error:
        elapsed = (timer() - started) * 1000.0
        message = type(error).__name__ + ": " + str(error)
        return HttpResult(
            fixture.request_id, fixture.method, path, 0, None, elapsed, message
        )
    elapsed = (timer() - started) * 1000.0
    parsed = parse_body(text)
    return HttpResult(fixture.request_id, fixture.method, path, status, parsed, elapsed)


def save_variables(fixture, result, variables):
    for name, path in fixture.save.items():
        if result.error != "":
            continue
        try:
            variables[name] = extract(result.body, path)
        except PathError:
            result.error = "cannot save " + name + " from " + path


def parse_body(text):
    if text == "":
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


def http_send(method, url, headers, data, timeout):
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as reply:
            return reply.status, reply.read().decode("utf-8")
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode("utf-8")


def summarize(pairs):
    differences = 0
    errors = 0
    for pair in pairs:
        if pair.old.status != pair.new.status:
            differences += 1
        if pair.old.error != "":
            errors += 1
        if pair.new.error != "":
            errors += 1
    return {
        "requests": len(pairs),
        "status_differences": differences,
        "errors": errors,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(prog="replay")
    parser.add_argument("--old", required=True)
    parser.add_argument("--new", required=True)
    parser.add_argument("--fixtures", required=True)
    parser.add_argument("--out")
    parser.add_argument("--start", default=DEFAULT_START)
    parser.add_argument("--timeout-ms", type=int, default=DEFAULT_TIMEOUT_MS)
    args = parser.parse_args(argv)
    try:
        fixtures = load_fixtures(args.fixtures)
    except (OSError, FixtureError) as error:
        print(error, file=sys.stderr)
        return 2
    setup_telemetry()
    with stage("ci.replay", {"fixtures": len(fixtures)}) as span:
        pairs = replay_pair(
            args.old.rstrip("/"),
            args.new.rstrip("/"),
            fixtures,
            start=args.start,
            timeout_ms=args.timeout_ms,
        )
        summary = summarize(pairs)
        span.set_attribute("status_differences", summary["status_differences"])
        span.set_attribute("errors", summary["errors"])
    print(json.dumps(summary))
    if args.out:
        rows = []
        for pair in pairs:
            rows.append(asdict(pair))
        with open(args.out, "w", encoding="utf-8") as handle:
            json.dump(rows, handle, indent=2)
    if summary["errors"] > 0:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
