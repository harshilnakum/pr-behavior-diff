import argparse
import json
import sys

RATE_NAMES = ["precision", "recall", "f1", "false_positive_rate", "accuracy"]
COST_NAMES = ["mean_seconds", "p95_seconds", "mean_tokens", "p95_tokens", "usd"]
BUCKETS = ["benign", "documented", "regression", "misleading"]


class CompareError(ValueError):
    pass


def load(path):
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except json.JSONDecodeError:
        raise CompareError("not valid json: " + path) from None
    for key in ["mode", "results", "score", "cost"]:
        if key not in data:
            raise CompareError(path + " has no " + key)
    return data


def show(value):
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return format(value, ".3f")
    return str(value)


def metric_table(rules, model):
    lines = []
    lines.append("| metric | " + rules["mode"] + " | " + model["mode"] + " |")
    lines.append("| --- | --- | --- |")
    for name in RATE_NAMES:
        left = rules["score"]["rates"][name]
        right = model["score"]["rates"][name]
        lines.append("| " + name + " | " + show(left) + " | " + show(right) + " |")
    return lines


def cost_table(rules, model):
    lines = []
    lines.append("| cost | " + rules["mode"] + " | " + model["mode"] + " |")
    lines.append("| --- | --- | --- |")
    for name in COST_NAMES:
        left = rules["cost"][name]
        right = model["cost"][name]
        lines.append("| " + name + " | " + show(left) + " | " + show(right) + " |")
    return lines


def bucket_table(rules, model):
    lines = []
    head = "| bucket | " + rules["mode"] + " right | "
    head += model["mode"] + " right |"
    lines.append(head)
    lines.append("| --- | --- | --- |")
    for bucket in BUCKETS:
        left = rules["score"]["buckets"][bucket]
        right = model["score"]["buckets"][bucket]
        total = left["tp"] + left["fn"] + left["fp"] + left["tn"]
        left_right = left["tp"] + left["tn"]
        right_right = right["tp"] + right["tn"]
        lines.append(
            "| "
            + bucket
            + " | "
            + str(left_right)
            + " of "
            + str(total)
            + " | "
            + str(right_right)
            + " of "
            + str(total)
            + " |"
        )
    return lines


def wrong_ids(summary):
    ids = []
    for miss in summary["score"]["misses"]:
        ids.append(miss["id"])
    return ids


def changes(rules, model):
    before = wrong_ids(rules)
    after = wrong_ids(model)
    fixed = []
    broken = []
    for pr_id in before:
        if pr_id not in after:
            fixed.append(pr_id)
    for pr_id in after:
        if pr_id not in before:
            broken.append(pr_id)
    still = []
    for pr_id in before:
        if pr_id in after:
            still.append(pr_id)
    return {"fixed": sorted(fixed), "broken": sorted(broken), "still": sorted(still)}


def id_list(title, ids):
    lines = ["", title + " (" + str(len(ids)) + ")"]
    for pr_id in ids:
        lines.append("- " + pr_id)
    return lines


def render(rules, model):
    if rules["results"].keys() != model["results"].keys():
        raise CompareError("the two runs cover different pull requests")
    lines = []
    lines.append("Pull requests: " + str(len(rules["results"])))
    if model["model"] != "":
        lines.append("")
        lines.append("Model: " + model["model"])
    lines.append("")
    lines.extend(metric_table(rules, model))
    lines.append("")
    lines.extend(bucket_table(rules, model))
    lines.append("")
    lines.extend(cost_table(rules, model))
    moved = changes(rules, model)
    lines.extend(id_list("Fixed by the model", moved["fixed"]))
    lines.extend(id_list("Broken by the model", moved["broken"]))
    lines.extend(id_list("Wrong in both runs", moved["still"]))
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--rules", default="evals/results/rules.json")
    parser.add_argument("--model", default="evals/results/model.json")
    parser.add_argument("--md")
    args = parser.parse_args(argv)
    try:
        rules = load(args.rules)
        model = load(args.model)
        text = render(rules, model)
    except (CompareError, OSError) as error:
        print("error: " + str(error), file=sys.stderr)
        return 2
    print(text, end="")
    if args.md:
        with open(args.md, "w", encoding="utf-8") as handle:
            handle.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
