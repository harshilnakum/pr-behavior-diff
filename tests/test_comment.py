from pr_behavior_diff.comment import (
    MAX_COMMENT_CHARS,
    MAX_ROWS,
    clean_text,
    pick_status,
    render_comment,
)
from pr_behavior_diff.github import MARKER
from pr_behavior_diff.policy import Decision, ItemDecision


def make_item(number=1, severity="WARN", label="UNSURE", reason="r", note="n"):
    return ItemDecision(
        diff_id="HTTP-" + str(number).zfill(3),
        severity=severity,
        label=label,
        rule_id=None,
        reason=reason,
        escalated=False,
        note=note,
    )


def make_decision(items=None, verdict="WARN", fallback=False, status="DONE"):
    return Decision(
        verdict=verdict,
        next_state="PUBLISHING",
        fallback=fallback,
        agent_status=status,
        summary="",
        items=items or [],
    )


def test_comment_starts_with_the_marker_and_names_the_verdict():
    text = render_comment(make_decision([make_item()], "WARN"))
    assert text.startswith(MARKER + "\n")
    assert "## Behavior diff: WARN" in text
    assert "Behavior changed, please review." in text


def test_pass_has_no_table():
    text = render_comment(make_decision([], "PASS"))
    assert "No behavior differences." in text
    assert "| ID |" not in text


def test_fail_rows_come_first():
    items = [
        make_item(1, "INFO"),
        make_item(2, "WARN"),
        make_item(3, "FAIL"),
        make_item(4, "FAIL"),
    ]
    text = render_comment(make_decision(items, "FAIL"))
    order = []
    for number in ("003", "004", "002", "001"):
        order.append(text.index("HTTP-" + number))
    assert order == sorted(order)


def test_fallback_banner_names_the_agent_status():
    decision = make_decision([make_item()], "WARN", True, "BUDGET_EXCEEDED")
    text = render_comment(decision)
    assert "did not finish (BUDGET_EXCEEDED)" in text
    assert "rules alone decided" in text


def test_no_banner_without_a_fallback():
    text = render_comment(make_decision([make_item()]))
    assert "did not finish" not in text


def test_rows_are_capped_and_the_rest_is_counted():
    items = []
    for number in range(MAX_ROWS + 7):
        items.append(make_item(number))
    text = render_comment(make_decision(items))
    assert text.count("| HTTP-") == MAX_ROWS
    assert "7 more in decision.json." in text


def test_a_huge_comment_is_cut_to_fit():
    items = []
    for number in range(MAX_ROWS):
        items.append(make_item(number, reason="y" * 5000, note="z" * 5000))
    decision = make_decision(items)
    decision.summary = "s" * 3000
    text = render_comment(decision)
    assert len(text) <= MAX_COMMENT_CHARS


def test_the_cut_drops_rows_when_the_head_alone_is_too_big(monkeypatch):
    monkeypatch.setattr("pr_behavior_diff.comment.MAX_COMMENT_CHARS", 400)
    items = []
    for number in range(10):
        items.append(make_item(number, reason="w" * 150))
    text = render_comment(make_decision(items))
    assert len(text) <= 400 or "| HTTP-" not in text
    assert "more in decision.json." in text


def test_footer_shows_a_short_sha_and_the_run_link():
    text = render_comment(
        make_decision([], "PASS"), "0123456789abcdef", "https://ci.example/run/9"
    )
    assert "Updated for commit 0123456, run https://ci.example/run/9." in text


def test_no_footer_without_sha_or_link():
    assert "Updated for" not in render_comment(make_decision([], "PASS"))


def test_error_comment_has_the_marker_and_a_reason():
    text = render_comment(None, "abcdef0123", None, "decision file unreadable")
    assert text.startswith(MARKER + "\n")
    assert "## Behavior diff: no result" in text
    assert "Reason: decision file unreadable" in text
    assert "Updated for commit abcdef0." in text


def test_untrusted_text_cannot_mention_link_or_inject_html():
    nasty = "@everyone see [x](http://evil) <img src=x> #1 `code` a|b\nline"
    cleaned = clean_text(nasty)
    assert "@everyone" not in cleaned
    assert "@\u200beveryone" in cleaned
    assert "<img" not in cleaned
    assert "[x]" not in cleaned
    assert "#1" not in cleaned
    assert "`" not in cleaned
    assert "|" not in cleaned
    assert "\n" not in cleaned


def test_ampersands_are_escaped_before_angle_brackets():
    assert clean_text("a & <b>") == "a &amp; &lt;b&gt;"


def test_long_cells_are_cut():
    assert clean_text("x" * 500) == "x" * 200 + "..."
    assert clean_text("x" * 200) == "x" * 200


def test_table_cells_are_cleaned():
    item = make_item(reason="@team <b>", note="a|b")
    text = render_comment(make_decision([item]))
    assert "@team" not in text
    assert "<b>" not in text
    assert "a/b" in text


def test_summary_is_cleaned_and_shown():
    decision = make_decision([make_item()])
    decision.summary = "Refund now rounds @bob"
    text = render_comment(decision)
    assert "Refund now rounds @\u200bbob" in text


def test_fail_status_counts_blocking_items():
    items = [make_item(1, "FAIL"), make_item(2, "FAIL"), make_item(3, "WARN")]
    state, text = pick_status(make_decision(items, "FAIL"))
    assert state == "failure"
    assert text == "2 blocking, 3 total"


def test_warn_status_is_a_success_with_a_count():
    state, text = pick_status(make_decision([make_item(), make_item(2)], "WARN"))
    assert state == "success"
    assert text == "2 differences to review"


def test_pass_status():
    state, text = pick_status(make_decision([], "PASS"))
    assert (state, text) == ("success", "No behavior differences")


def test_fallback_is_marked_in_the_status():
    decision = make_decision([make_item()], "WARN", True, "LLM_ERROR")
    state, text = pick_status(decision)
    assert state == "success"
    assert text.endswith("(rules only)")


def test_error_status():
    state, text = pick_status(None, "boom")
    assert state == "error"
    assert text == "Run failed before a verdict"


def test_the_cut_removes_rows_five_at_a_time(monkeypatch):
    monkeypatch.setattr("pr_behavior_diff.comment.MAX_COMMENT_CHARS", 1500)
    items = []
    for number in range(20):
        items.append(make_item(number, reason="w" * 150))
    text = render_comment(make_decision(items))
    shown = text.count("| HTTP-")
    assert len(text) <= 1500
    assert shown > 0
    assert shown % 5 == 0
