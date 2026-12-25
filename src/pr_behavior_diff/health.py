import argparse
import http.client
import sys
import time
import urllib.error
import urllib.request

from pr_behavior_diff.telemetry import setup_telemetry, stage


class HealthTimeout(Exception):
    pass


def wait_for_health(
    url,
    timeout=60.0,
    interval=1.0,
    fetch=None,
    sleep=time.sleep,
    clock=time.monotonic,
):
    if fetch is None:
        fetch = fetch_status
    deadline = clock() + timeout
    last = "no attempt made"
    while True:
        last = try_once(fetch, url)
        if last == "":
            return
        if clock() >= deadline:
            message = url + " not healthy after "
            message += str(timeout) + "s: " + last
            raise HealthTimeout(message)
        sleep(interval)


def wait_for_all(urls, timeout=60.0, interval=1.0, **kwargs):
    for url in urls:
        wait_for_health(url, timeout, interval, **kwargs)


def fetch_status(url, request_timeout=2.0):
    try:
        with urllib.request.urlopen(url, timeout=request_timeout) as reply:
            return reply.status
    except urllib.error.HTTPError as error:
        return error.code


def try_once(fetch, url):
    try:
        status = fetch(url)
    except (OSError, http.client.HTTPException) as error:
        return type(error).__name__ + ": " + str(error)
    if status == 200:
        return ""
    return "status " + str(status)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="wait-for-health")
    parser.add_argument("urls", nargs="+")
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument("--interval", type=float, default=1.0)
    args = parser.parse_args(argv)
    setup_telemetry()
    with stage("ci.provision", {"urls": len(args.urls)}) as span:
        try:
            wait_for_all(args.urls, args.timeout, args.interval)
        except HealthTimeout as error:
            span.set_attribute("healthy", False)
            print(error, file=sys.stderr)
            return 1
        span.set_attribute("healthy", True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
