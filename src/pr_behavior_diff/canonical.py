import json
import re
from dataclasses import dataclass, field

from pr_behavior_diff.jsonpath import PathError, matches, parse_pattern


class RulesError(ValueError):
    pass


@dataclass
class Rules:
    ignore_steps: list = field(default_factory=list)
    unordered_steps: list = field(default_factory=list)
    masks: list = field(default_factory=list)


def default_masks():
    return dict(DEFAULT_MASKS)


def make_rules(ignore_json_paths=None, unordered_array_paths=None, mask_regex=None):
    if mask_regex is None:
        mask_regex = default_masks()
    rules = Rules()
    rules.ignore_steps = parse_patterns(ignore_json_paths)
    rules.unordered_steps = parse_patterns(unordered_array_paths)
    for name, pattern in mask_regex.items():
        try:
            compiled = re.compile(pattern)
        except re.error as error:
            raise RulesError("bad mask " + name + ": " + str(error)) from error
        rules.masks.append((name, compiled))
    return rules


def rules_from_config(config):
    if config is None:
        return make_rules()
    if not isinstance(config, dict):
        raise RulesError("normalization must be a mapping")
    for key in config:
        if key not in CONFIG_KEYS:
            raise RulesError("unknown normalization key: " + str(key))
    return make_rules(
        config.get("ignore_json_paths"),
        config.get("unordered_array_paths"),
        config.get("mask_regex"),
    )


def parse_patterns(paths):
    result = []
    if paths is None:
        return result
    for path in paths:
        try:
            result.append(parse_pattern(path))
        except PathError as error:
            raise RulesError(str(error)) from error
    return result


def canonicalize(value, rules):
    return walk(value, rules, [])


def canonical_text(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def is_unordered(steps, rules):
    return any_match(rules.unordered_steps, steps)


def is_ignored(steps, rules):
    return any_match(rules.ignore_steps, steps)


def any_match(patterns, steps):
    for pattern in patterns:
        if matches(pattern, steps):
            return True
    return False


def walk(value, rules, steps):
    if isinstance(value, dict):
        return walk_object(value, rules, steps)
    if isinstance(value, list):
        return walk_array(value, rules, steps)
    if isinstance(value, str):
        return mask_text(value, rules)
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def walk_object(value, rules, steps):
    result = {}
    for key in sorted(value):
        child = steps + [key]
        if is_ignored(child, rules):
            continue
        result[key] = walk(value[key], rules, child)
    return result


def walk_array(value, rules, steps):
    items = []
    for i in range(len(value)):
        child = steps + [i]
        if is_ignored(child, rules):
            continue
        items.append(walk(value[i], rules, child))
    if is_unordered(steps, rules):
        items.sort(key=canonical_text)
    return items


def mask_text(text, rules):
    for name, compiled in rules.masks:
        text = compiled.sub("<" + name + ">", text)
    return text


CONFIG_KEYS = ("ignore_json_paths", "unordered_array_paths", "mask_regex")
DEFAULT_MASKS = {
    "iso8601": (
        r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}"
        r"(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?"
    ),
    "uuid": (
        r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
        r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
    ),
}
