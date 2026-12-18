import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from pr_behavior_diff.jsonpath import PathError, parse_path
from pr_behavior_diff.template import find_names


class FixtureError(ValueError):
    pass


@dataclass
class Fixture:
    request_id: str
    method: str
    path: str
    headers: dict = field(default_factory=dict)
    body: object = None
    save: dict = field(default_factory=dict)
    advance_seconds: float | None = None
    line: int = 0


def load_fixtures(path):
    text = Path(path).read_text(encoding="utf-8")
    return parse_fixtures(text)


def parse_fixtures(text):
    fixtures = []
    seen_ids = set()
    saved = set()
    number = 0
    for raw in text.splitlines():
        number += 1
        if raw.strip() == "":
            continue
        fixture = parse_line(raw, number)
        if fixture.request_id in seen_ids:
            fail(number, "duplicate request_id " + fixture.request_id)
        seen_ids.add(fixture.request_id)
        check_names(fixture, saved)
        for name in fixture.save:
            saved.add(name)
        fixtures.append(fixture)
    return fixtures


def parse_line(raw, number):
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as error:
        fail(number, "not valid JSON: " + error.msg)
    if not isinstance(data, dict):
        fail(number, "each line must be a JSON object")
    unknown = set(data) - ALLOWED_KEYS
    if len(unknown) > 0:
        fail(number, "unknown key " + sorted(unknown)[0])
    for key in REQUIRED_KEYS:
        if key not in data:
            fail(number, "missing key " + key)
    request_id = data["request_id"]
    if not isinstance(request_id, str) or request_id.strip() == "":
        fail(number, "request_id must be a non-empty string")
    method = data["method"]
    if not isinstance(method, str) or method.upper() not in METHODS:
        fail(number, "unsupported method " + str(method))
    path = data["path"]
    if not isinstance(path, str) or not path.startswith("/"):
        fail(number, "path must start with /")
    headers = read_headers(data.get("headers", {}), number)
    save = read_save(data.get("save", {}), number)
    advance = read_advance(data.get("advance_seconds"), number)
    return Fixture(
        request_id=request_id,
        method=method.upper(),
        path=path,
        headers=headers,
        body=data.get("body"),
        save=save,
        advance_seconds=advance,
        line=number,
    )


def read_headers(value, number):
    if not isinstance(value, dict):
        fail(number, "headers must be an object")
    for key, item in value.items():
        if not isinstance(item, str):
            fail(number, "header " + key + " must be a string")
    return dict(value)


def read_save(value, number):
    if not isinstance(value, dict):
        fail(number, "save must be an object")
    for name, path in value.items():
        if NAME_PATTERN.match(name) is None:
            fail(number, "bad variable name " + name)
        try:
            parse_path(path)
        except PathError as error:
            fail(number, str(error))
    return dict(value)


def read_advance(value, number):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float):
        fail(number, "advance_seconds must be a number")
    if value < 0:
        fail(number, "advance_seconds cannot be negative")
    return float(value)


def check_names(fixture, saved):
    used = find_names(fixture.path)
    used.extend(find_names(fixture.headers))
    used.extend(find_names(fixture.body))
    for name in used:
        if name not in saved:
            fail(fixture.line, "variable {" + name + "} is not saved earlier")


def fail(number, message):
    raise FixtureError("line " + str(number) + ": " + message)


REQUIRED_KEYS = ("request_id", "method", "path")
ALLOWED_KEYS = {
    "request_id",
    "method",
    "path",
    "headers",
    "body",
    "save",
    "advance_seconds",
}
METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE"}
NAME_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
