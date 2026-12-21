import re
from dataclasses import dataclass, field

from sqlalchemy import create_engine, text

from pr_behavior_diff.models import DiffItem

NAME_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
NO_REQUEST = "unattributed"
CONFIG_KEYS = ("tables",)
TABLE_KEYS = ("business_key", "ignore_columns")
PLAIN_TYPES = (str, int, float, bool)


class DbRulesError(ValueError):
    pass


class DbDiffError(ValueError):
    pass


@dataclass
class TableRule:
    business_key: list = field(default_factory=list)
    ignore_columns: list = field(default_factory=list)


def db_rules_from_config(config):
    if not isinstance(config, dict):
        raise DbRulesError("database rules must be a mapping")
    for key in config:
        if key not in CONFIG_KEYS:
            raise DbRulesError("unknown database key: " + str(key))
    tables = config.get("tables")
    if not isinstance(tables, dict) or len(tables) == 0:
        raise DbRulesError("tables must be a non-empty mapping")
    rules = {}
    for name, body in tables.items():
        check_name(name)
        rules[name] = make_table_rule(name, body)
    return rules


def make_table_rule(table, body):
    if not isinstance(body, dict):
        raise DbRulesError("table " + table + " must be a mapping")
    for key in body:
        if key not in TABLE_KEYS:
            raise DbRulesError("unknown key " + str(key) + " in " + table)
    business_key = read_names(table, body, "business_key")
    ignore_columns = read_names(table, body, "ignore_columns")
    if len(business_key) == 0:
        raise DbRulesError("table " + table + " has no business_key")
    for column in business_key:
        if column in ignore_columns:
            raise DbRulesError("table " + table + " ignores key column " + column)
    return TableRule(business_key, ignore_columns)


def read_names(table, body, key):
    names = body.get(key, [])
    if not isinstance(names, list):
        raise DbRulesError(table + "." + key + " must be a list")
    for name in names:
        check_name(name)
    return list(names)


def check_name(name):
    if not isinstance(name, str) or NAME_PATTERN.match(name) is None:
        raise DbRulesError("bad name: " + str(name))


def snapshot_tables(url, rules):
    engine = create_engine(url)
    tables = {}
    with engine.connect() as conn:
        for table in sorted(rules):
            result = conn.execute(text("SELECT * FROM " + table))
            rows = []
            for row in result.mappings():
                rows.append(plain_row(row))
            tables[table] = rows
    engine.dispose()
    return tables


def plain_row(row):
    result = {}
    for column, value in row.items():
        if value is not None and not isinstance(value, PLAIN_TYPES):
            value = str(value)
        result[column] = value
    return result


def diff_tables(old_tables, new_tables, rules):
    items = []
    for table in sorted(rules):
        rule = rules[table]
        old_rows = index_rows(table, old_tables.get(table, []), rule, "old")
        new_rows = index_rows(table, new_tables.get(table, []), rule, "new")
        diff_rows(table, old_rows, new_rows, rule, items)
    for i in range(len(items)):
        items[i].diff_id = "PG-" + str(i + 1).zfill(3)
    return items


def index_rows(table, rows, rule, side):
    indexed = {}
    for row in rows:
        key = key_text(table, row, rule)
        if key in indexed:
            raise DbDiffError(side + " " + table + " has two rows with key " + key)
        indexed[key] = row
    return indexed


def key_text(table, row, rule):
    parts = []
    for column in rule.business_key:
        if column not in row:
            raise DbDiffError(table + " has no column " + column)
        parts.append(column + "=" + str(row[column]))
    return ",".join(parts)


def diff_rows(table, old_rows, new_rows, rule, items):
    keys = sorted(set(old_rows) | set(new_rows))
    for key in keys:
        target = table + "[" + key + "]"
        if key not in new_rows:
            old_row = visible(old_rows[key], rule)
            items.append(make_item(target, "removed", old_row, None))
        elif key not in old_rows:
            new_row = visible(new_rows[key], rule)
            items.append(make_item(target, "added", None, new_row))
        else:
            old_row = visible(old_rows[key], rule)
            new_row = visible(new_rows[key], rule)
            diff_columns(target, old_row, new_row, items)


def diff_columns(target, old_row, new_row, items):
    columns = sorted(set(old_row) | set(new_row))
    for column in columns:
        path = target + "." + column
        if column not in new_row:
            items.append(make_item(path, "removed", old_row[column], None))
        elif column not in old_row:
            items.append(make_item(path, "added", None, new_row[column]))
        elif old_row[column] != new_row[column]:
            old_value = old_row[column]
            new_value = new_row[column]
            items.append(make_item(path, "modified", old_value, new_value))


def visible(row, rule):
    result = {}
    for column, value in row.items():
        if column not in rule.ignore_columns:
            result[column] = value
    return result


def make_item(target, change_type, old, new):
    return DiffItem(
        diff_id="",
        layer="postgres",
        target=target,
        change_type=change_type,
        old_value=old,
        new_value=new,
        triggering_request_id=NO_REQUEST,
    )
