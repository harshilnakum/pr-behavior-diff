from pr_behavior_diff.github import MARKER

MAX_COMMENT_CHARS = 60000
MAX_ROWS = 25
MAX_CELL_CHARS = 200
ZERO_WIDTH = "\u200b"
RANK = {"FAIL": 0, "WARN": 1, "INFO": 2}
HEADLINES = {
    "PASS": "No behavior differences",
    "WARN": "Behavior changed, please review",
    "FAIL": "Behavior changed in a way the policy blocks",
}
STATE_FOR = {"PASS": "success", "WARN": "success", "FAIL": "failure"}
STATE_ERROR = "error"


def render_comment(decision, sha=None, run_url=None, error=None):
    if error is not None:
        return finish(error_lines(error, sha, run_url))
    rows = sorted_items(decision)
    lines = head_lines(decision)
    shown = len(rows)
    if shown > MAX_ROWS:
        shown = MAX_ROWS
    while True:
        text = finish(lines + table_lines(rows, shown) + foot_lines(sha, run_url))
        if len(text) <= MAX_COMMENT_CHARS or shown == 0:
            return text
        shown = shown - 5
        if shown < 0:
            shown = 0


def pick_status(decision, error=None):
    if error is not None:
        return STATE_ERROR, "Run failed before a verdict"
    count = len(decision.items)
    worst = decision.verdict
    if worst == "FAIL":
        text = str(count_of(decision, "FAIL")) + " blocking, " + str(count) + " total"
    elif worst == "WARN":
        text = str(count) + " differences to review"
    else:
        text = "No behavior differences"
    if decision.fallback:
        text = text + " (rules only)"
    return STATE_FOR[worst], text


def count_of(decision, severity):
    total = 0
    for item in decision.items:
        if item.severity == severity:
            total = total + 1
    return total


def clean_text(value, limit=MAX_CELL_CHARS):
    text = str(value)
    text = text.replace("\r", " ").replace("\n", " ")
    text = text.replace("&", "&amp;")
    text = text.replace("<", "&lt;").replace(">", "&gt;")
    text = text.replace("|", "/").replace("`", "'")
    text = text.replace("[", "(").replace("]", ")")
    text = text.replace("@", "@" + ZERO_WIDTH)
    text = text.replace("#", "#" + ZERO_WIDTH)
    if len(text) > limit:
        text = text[:limit] + "..."
    return text


def sorted_items(decision):
    items = list(decision.items)
    items.sort(key=sort_key)
    return items


def sort_key(item):
    return (RANK[item.severity], item.diff_id)


def head_lines(decision):
    lines = [MARKER]
    lines.append("## Behavior diff: " + decision.verdict)
    lines.append("")
    lines.append(HEADLINES[decision.verdict] + ".")
    if decision.fallback:
        lines.append("")
        lines.append(
            "> The model review did not finish ("
            + clean_text(decision.agent_status, 40)
            + "), so the policy rules alone decided."
        )
    if decision.summary != "":
        lines.append("")
        lines.append(clean_text(decision.summary, 1500))
    return lines


def table_lines(rows, shown):
    if len(rows) == 0:
        return []
    lines = ["", "| ID | Severity | Review | Why | Review note |"]
    lines.append("| --- | --- | --- | --- | --- |")
    for item in rows[:shown]:
        cells = [
            clean_text(item.diff_id, 40),
            item.severity,
            clean_text(item.label, 40),
            clean_text(item.reason),
            clean_text(item.note),
        ]
        lines.append("| " + " | ".join(cells) + " |")
    hidden = len(rows) - shown
    if hidden > 0:
        lines.append("")
        lines.append(str(hidden) + " more in decision.json.")
    return lines


def foot_lines(sha, run_url):
    lines = [""]
    parts = []
    if sha is not None:
        parts.append("commit " + clean_text(sha[:7], 7))
    if run_url is not None:
        parts.append("run " + clean_text(run_url, 300))
    if len(parts) > 0:
        lines.append("Updated for " + ", ".join(parts) + ".")
    return lines


def error_lines(error, sha, run_url):
    lines = [MARKER]
    lines.append("## Behavior diff: no result")
    lines.append("")
    lines.append("The run stopped before it had a verdict.")
    lines.append("")
    lines.append("Reason: " + clean_text(error, 300))
    return lines + foot_lines(sha, run_url)


def finish(lines):
    return "\n".join(lines) + "\n"
