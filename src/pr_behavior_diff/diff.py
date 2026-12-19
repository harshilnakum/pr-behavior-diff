import argparse
import json
import sys

from pr_behavior_diff.canonical import (
    RulesError,
    canonical_text,
    canonicalize,
    is_unordered,
    make_rules,
    rules_from_config,
)
from pr_behavior_diff.models import DiffItem
from pr_behavior_diff.replay import HttpResult, PairResult


def diff_pairs(pairs, rules=None):
    if rules is None:
        rules = make_rules()
    items = []
    for pair in pairs:
        items.extend(diff_pair(pair, rules))
    for i in range(len(items)):
        items[i].diff_id = "HTTP-" + str(i + 1).zfill(3)
    return items


def diff_pair(pair, rules):
    items = []
    request_id = pair.request_id
    if pair.old.status != pair.new.status:
        items.append(
            make_item(
                request_id,
                request_id + " http_status",
                "status_changed",
                pair.old.status,
                pair.new.status,
            )
        )
    if pair.old.error != pair.new.error:
        items.append(
            make_item(
                request_id,
                request_id + " error",
                "modified",
                pair.old.error,
                pair.new.error,
            )
        )
    old_body = canonicalize(pair.old.body, rules)
    new_body = canonicalize(pair.new.body, rules)
    diff_values(old_body, new_body, [], rules, request_id, items)
    return items


def diff_values(old, new, steps, rules, request_id, items):
    old_kind = kind_of(old)
    new_kind = kind_of(new)
    if old_kind != new_kind:
        add_item(items, request_id, steps, "modified", old, new)
        return
    if old_kind == "object":
        diff_objects(old, new, steps, rules, request_id, items)
        return
    if old_kind == "array":
        diff_arrays(old, new, steps, rules, request_id, items)
        return
    if old != new:
        add_item(items, request_id, steps, "modified", old, new)


def diff_objects(old, new, steps, rules, request_id, items):
    keys = sorted(set(old) | set(new))
    for key in keys:
        child = steps + [key]
        if key not in new:
            add_item(items, request_id, child, "removed", old[key], None)
        elif key not in old:
            add_item(items, request_id, child, "added", None, new[key])
        else:
            diff_values(old[key], new[key], child, rules, request_id, items)


def diff_arrays(old, new, steps, rules, request_id, items):
    if is_unordered(steps, rules):
        diff_unordered(old, new, steps, request_id, items)
        return
    common = min(len(old), len(new))
    for i in range(common):
        diff_values(old[i], new[i], steps + [i], rules, request_id, items)
    for i in range(common, len(old)):
        add_item(items, request_id, steps + [i], "removed", old[i], None)
    for i in range(common, len(new)):
        add_item(items, request_id, steps + [i], "added", None, new[i])


def diff_unordered(old, new, steps, request_id, items):
    old_texts = []
    for value in old:
        old_texts.append(canonical_text(value))
    new_texts = []
    for value in new:
        new_texts.append(canonical_text(value))
    leftover = count_texts(new_texts)
    for i in range(len(old)):
        text = old_texts[i]
        if leftover.get(text, 0) > 0:
            leftover[text] -= 1
            continue
        add_item(items, request_id, steps + [i], "removed", old[i], None)
    spare = count_texts(old_texts)
    for i in range(len(new)):
        text = new_texts[i]
        if spare.get(text, 0) > 0:
            spare[text] -= 1
            continue
        add_item(items, request_id, steps + [i], "added", None, new[i])


def count_texts(texts):
    counts = {}
    for text in texts:
        counts[text] = counts.get(text, 0) + 1
    return counts


def kind_of(value):
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    return "object"


def add_item(items, request_id, steps, change_type, old, new):
    target = request_id + " " + path_text(steps)
    items.append(make_item(request_id, target, change_type, old, new))


def make_item(request_id, target, change_type, old, new):
    return DiffItem(
        diff_id="",
        layer="http",
        target=target,
        change_type=change_type,
        old_value=old,
        new_value=new,
        triggering_request_id=request_id,
    )


def path_text(steps):
    text = "$"
    for step in steps:
        if isinstance(step, int):
            text += "[" + str(step) + "]"
        else:
            text += "." + step
    return text


def pairs_from_rows(rows):
    pairs = []
    for row in rows:
        old = HttpResult(**row["old"])
        new = HttpResult(**row["new"])
        pairs.append(PairResult(row["request_id"], old, new))
    return pairs


def main(argv=None):
    parser = argparse.ArgumentParser(prog="diff")
    parser.add_argument("--pairs", required=True)
    parser.add_argument("--rules")
    parser.add_argument("--out")
    args = parser.parse_args(argv)
    try:
        rules = load_rules(args.rules)
        with open(args.pairs, encoding="utf-8") as handle:
            rows = json.load(handle)
        pairs = pairs_from_rows(rows)
    except (OSError, ValueError, KeyError, TypeError, RulesError) as error:
        print(error, file=sys.stderr)
        return 2
    items = diff_pairs(pairs, rules)
    print(json.dumps({"requests": len(pairs), "differences": len(items)}))
    if args.out:
        rows = []
        for item in items:
            rows.append(item.model_dump())
        with open(args.out, "w", encoding="utf-8") as handle:
            json.dump(rows, handle, indent=2)
    return 0


def load_rules(path):
    if path is None:
        return make_rules()
    with open(path, encoding="utf-8") as handle:
        return rules_from_config(json.load(handle))


if __name__ == "__main__":
    sys.exit(main())
