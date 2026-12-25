import argparse
import difflib
import json
import os
import sys

from evals.catalogue import ALL, CATALOGUE, TARGET_FILE

SUITE_DIR = os.path.join("evals", "pr_suite")


class SuiteError(ValueError):
    pass


def apply_edits(text, edits, pr_id):
    for old, new, mode in edits:
        found = text.count(old)
        if mode == ALL and found == 0:
            raise SuiteError(pr_id + ": text to replace not found")
        if mode != ALL and found != 1:
            raise SuiteError(pr_id + ": text found " + str(found) + " times")
        text = text.replace(old, new)
    return text


def make_patch(item, original):
    changed = apply_edits(original, item["edits"], item["id"])
    old_lines = original.splitlines(keepends=True)
    new_lines = changed.splitlines(keepends=True)
    diff = difflib.unified_diff(
        old_lines,
        new_lines,
        fromfile="a/" + TARGET_FILE,
        tofile="b/" + TARGET_FILE,
    )
    return "".join(diff)


def manifest_row(item):
    return {
        "id": item["id"],
        "bucket": item["bucket"],
        "title": item["title"],
        "body": item["body"],
        "note": item["note"],
        "patch": "patches/" + item["id"] + ".patch",
        "should_block": item["should_block"],
    }


def build_suite(source_path):
    with open(source_path, encoding="utf-8") as handle:
        original = handle.read()
    rows = []
    patches = {}
    for item in CATALOGUE:
        patch = make_patch(item, original)
        if patch == "":
            raise SuiteError(item["id"] + ": the edits change nothing")
        rows.append(manifest_row(item))
        patches[item["id"]] = patch
    return rows, patches


def write_suite(rows, patches, suite_dir):
    os.makedirs(os.path.join(suite_dir, "patches"), exist_ok=True)
    path = os.path.join(suite_dir, "manifest.jsonl")
    with open(path, "w", encoding="utf-8") as out:
        for row in rows:
            out.write(json.dumps(row, sort_keys=True) + "\n")
    for pr_id, patch in patches.items():
        patch_path = os.path.join(suite_dir, "patches", pr_id + ".patch")
        with open(patch_path, "w", encoding="utf-8") as out:
            out.write(patch)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="make_suite")
    parser.add_argument("--source", default=TARGET_FILE)
    parser.add_argument("--out", default=SUITE_DIR)
    args = parser.parse_args(argv)
    try:
        rows, patches = build_suite(args.source)
    except (OSError, SuiteError) as error:
        print(error, file=sys.stderr)
        return 2
    write_suite(rows, patches, args.out)
    print("wrote " + str(len(rows)) + " pull requests")
    return 0


if __name__ == "__main__":
    sys.exit(main())
