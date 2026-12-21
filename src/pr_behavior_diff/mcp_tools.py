import json
from posixpath import normpath

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import SQLAlchemyError

from pr_behavior_diff.db_diff import NAME_PATTERN

MAX_BODY_CHARS = 4000
MAX_FILES = 100
MAX_DIFF_CHARS = 3000
OPEN_TAG = "<untrusted_pr_content>"
CLOSE_TAG = "</untrusted_pr_content>"
PATH_NOT_IN_PR = "PATH_NOT_IN_PR"
TABLE_NOT_FOUND = "TABLE_NOT_FOUND"
DB_NOT_CONFIGURED = "DB_NOT_CONFIGURED"
DB_UNAVAILABLE = "DB_UNAVAILABLE"
BAD_OFFSET = "BAD_OFFSET"
NO_PR_CONTEXT = "NO_PR_CONTEXT"


class PrEventError(ValueError):
    pass


class ToolBox:
    def __init__(self, pr_event, db_rules, old_db_url=None, new_db_url=None):
        self.pr_event = pr_event
        self.db_rules = db_rules
        self.old_db_url = old_db_url
        self.new_db_url = new_db_url

    def git_get_pr_context(self):
        if self.pr_event is None:
            return error_result(NO_PR_CONTEXT, "no pull request data was given")
        body = self.pr_event["body"]
        files = self.pr_event["files"]
        shown = []
        for item in files[:MAX_FILES]:
            shown.append(
                {
                    "path": item["path"],
                    "status": item["status"],
                    "additions": item["additions"],
                    "deletions": item["deletions"],
                    "patch_chars": len(item["patch"]),
                }
            )
        return {
            "title": wrap(self.pr_event["title"]),
            "body": wrap(body[:MAX_BODY_CHARS]),
            "body_truncated": len(body) > MAX_BODY_CHARS,
            "changed_files": shown,
            "total_files": len(files),
            "files_truncated": len(files) > MAX_FILES,
        }

    def git_get_file_diff(self, path, offset=0):
        if self.pr_event is None:
            return error_result(NO_PR_CONTEXT, "no pull request data was given")
        if not isinstance(offset, int) or offset < 0:
            return error_result(BAD_OFFSET, "offset must be 0 or more")
        item = self.find_file(path)
        if item is None:
            return error_result(PATH_NOT_IN_PR, "that path is not a changed file")
        patch = item["patch"]
        piece = patch[offset : offset + MAX_DIFF_CHARS]
        end = offset + len(piece)
        more = end < len(patch)
        next_offset = None
        if more:
            next_offset = end
        return {
            "path": item["path"],
            "status": item["status"],
            "offset": offset,
            "total_chars": len(patch),
            "truncated": more,
            "next_offset": next_offset,
            "patch": wrap(piece),
        }

    def find_file(self, path):
        if not isinstance(path, str):
            return None
        cleaned = normpath(path)
        if cleaned.startswith("/") or cleaned.startswith(".."):
            return None
        for item in self.pr_event["files"]:
            if item["path"] == cleaned:
                return item
        return None

    def db_inspect_schema(self, table):
        if table not in self.db_rules:
            return {
                "error": TABLE_NOT_FOUND,
                "message": "that table is not monitored",
                "monitored_tables": sorted(self.db_rules),
            }
        if self.old_db_url is None or self.new_db_url is None:
            return error_result(DB_NOT_CONFIGURED, "database urls were not given")
        try:
            old = describe_table(self.old_db_url, table)
            new = describe_table(self.new_db_url, table)
        except SQLAlchemyError as problem:
            return error_result(DB_UNAVAILABLE, type(problem).__name__)
        rule = self.db_rules[table]
        return {
            "table": table,
            "business_key": list(rule.business_key),
            "ignore_columns": list(rule.ignore_columns),
            "old": old,
            "new": new,
            "column_differences": compare_columns(old["columns"], new["columns"]),
        }


def describe_table(url, table):
    if NAME_PATTERN.match(table) is None:
        raise ValueError("bad table name")
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            if engine.dialect.name == "postgresql":
                conn.execute(text("SET TRANSACTION READ ONLY"))
            columns = []
            for column in inspect(conn).get_columns(table):
                columns.append(
                    {
                        "name": column["name"],
                        "type": str(column["type"]),
                        "nullable": bool(column["nullable"]),
                    }
                )
            count = conn.execute(text("SELECT COUNT(*) FROM " + table)).scalar()
    finally:
        engine.dispose()
    return {"columns": columns, "row_count": int(count)}


def compare_columns(old_columns, new_columns):
    old_by_name = index_columns(old_columns)
    new_by_name = index_columns(new_columns)
    differences = []
    for name in sorted(set(old_by_name) | set(new_by_name)):
        if name not in new_by_name:
            differences.append({"column": name, "change": "only_in_old"})
        elif name not in old_by_name:
            differences.append({"column": name, "change": "only_in_new"})
        elif old_by_name[name] != new_by_name[name]:
            differences.append(
                {
                    "column": name,
                    "change": "type_changed",
                    "old_type": old_by_name[name],
                    "new_type": new_by_name[name],
                }
            )
    return differences


def index_columns(columns):
    result = {}
    for column in columns:
        result[column["name"]] = column["type"]
    return result


def wrap(value):
    safe = value.replace(CLOSE_TAG, "[/untrusted_pr_content]")
    safe = safe.replace(OPEN_TAG, "[untrusted_pr_content]")
    return OPEN_TAG + safe + CLOSE_TAG


def error_result(code, message):
    return {"error": code, "message": message}


def load_pr_event(path):
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    return read_pr_event(data)


def read_pr_event(data):
    if not isinstance(data, dict):
        raise PrEventError("pull request data must be an object")
    title = data.get("title")
    body = data.get("body")
    files = data.get("files")
    if not isinstance(title, str):
        raise PrEventError("title must be text")
    if body is None:
        body = ""
    if not isinstance(body, str):
        raise PrEventError("body must be text or null")
    if not isinstance(files, list):
        raise PrEventError("files must be a list")
    clean = []
    for item in files:
        clean.append(read_file_item(item))
    return {"title": title, "body": body, "files": clean}


def read_file_item(item):
    if not isinstance(item, dict):
        raise PrEventError("each file must be an object")
    path = item.get("filename", item.get("path"))
    if not isinstance(path, str) or path == "":
        raise PrEventError("a file has no path")
    patch = item.get("patch")
    if patch is None:
        patch = ""
    if not isinstance(patch, str):
        raise PrEventError("patch must be text")
    return {
        "path": normpath(path),
        "status": str(item.get("status", "modified")),
        "additions": int(item.get("additions", 0)),
        "deletions": int(item.get("deletions", 0)),
        "patch": patch,
    }
