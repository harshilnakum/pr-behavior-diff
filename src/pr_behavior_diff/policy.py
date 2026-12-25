import json
import re

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from pr_behavior_diff.telemetry import stage

VERDICT_PASS = "PASS"
VERDICT_WARN = "WARN"
VERDICT_FAIL = "FAIL"
SEVERITY_INFO = "INFO"
SEVERITY_WARN = "WARN"
SEVERITY_FAIL = "FAIL"
LABEL_INTENDED = "INTENDED"
LABEL_UNINTENDED = "UNINTENDED"
LABEL_UNSURE = "UNSURE"
LABEL_NOT_REVIEWED = "NOT_REVIEWED"
STATE_PUBLISHING = "PUBLISHING"
STATE_FALLBACK_WARN = "FALLBACK_WARN"
AGENT_DONE = "DONE"
DEFAULT_SEVERITY = SEVERITY_WARN
MAX_NOTE_CHARS = 200


class PolicyError(ValueError):
    pass


class PolicyRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    severity: str
    reason: str
    layer: str | None = None
    change_type: str | None = None
    target_pattern: str | None = None

    @field_validator("severity")
    @classmethod
    def check_severity(cls, value):
        if value not in SEVERITY_RANK:
            raise ValueError("severity must be INFO, WARN or FAIL")
        return value

    @field_validator("target_pattern")
    @classmethod
    def check_pattern(cls, value):
        if value is not None:
            re.compile(value)
        return value


class ItemDecision(BaseModel):
    diff_id: str
    severity: str
    label: str
    rule_id: str | None = None
    reason: str = ""
    escalated: bool = False
    note: str = ""


class Decision(BaseModel):
    verdict: str
    next_state: str
    fallback: bool = False
    agent_status: str = "NOT_RUN"
    summary: str = ""
    items: list[ItemDecision] = Field(default_factory=list)


SEVERITY_RANK = {SEVERITY_INFO: 0, SEVERITY_WARN: 1, SEVERITY_FAIL: 2}
RANK_SEVERITY = {0: SEVERITY_INFO, 1: SEVERITY_WARN, 2: SEVERITY_FAIL}
RANK_VERDICT = {0: VERDICT_PASS, 1: VERDICT_WARN, 2: VERDICT_FAIL}


def parse_rules(data):
    if not isinstance(data, dict) or not isinstance(data.get("rules"), list):
        raise PolicyError("policy must be an object with a rules list")
    rules = []
    seen = set()
    for raw in data["rules"]:
        try:
            rule = PolicyRule.model_validate(raw)
        except (ValidationError, re.error) as error:
            raise PolicyError("bad rule: " + str(error)) from error
        if rule.id in seen:
            raise PolicyError("duplicate rule id " + rule.id)
        seen.add(rule.id)
        rules.append(rule)
    return rules


def load_rules(path):
    with open(path, encoding="utf-8") as handle:
        return parse_rules(json.load(handle))


def rule_matches(rule, item):
    if rule.layer is not None and rule.layer != item.layer:
        return False
    if rule.change_type is not None and rule.change_type != item.change_type:
        return False
    if rule.target_pattern is not None:
        if re.search(rule.target_pattern, pattern_text(item)) is None:
            return False
    return True


def pattern_text(item):
    if item.layer != "http":
        return item.target
    parts = item.target.split(" ", 1)
    if len(parts) == 2:
        return parts[1]
    return item.target


def rule_for_item(rules, item):
    best = None
    for rule in rules:
        if not rule_matches(rule, item):
            continue
        if best is None:
            best = rule
        elif SEVERITY_RANK[rule.severity] > SEVERITY_RANK[best.severity]:
            best = rule
    return best


def decide_item(item, rules, review):
    rule = rule_for_item(rules, item)
    severity = DEFAULT_SEVERITY
    rule_id = None
    reason = "no rule matched"
    if rule is not None:
        severity = rule.severity
        rule_id = rule.id
        reason = rule.reason
    label = LABEL_NOT_REVIEWED
    note = ""
    if review is not None:
        label = review.label
        note = review.reason
    escalated = False
    rank = SEVERITY_RANK[severity]
    if label == LABEL_UNINTENDED and rank < 2:
        rank += 1
        escalated = True
        reason = reason + "; the review marked it unintended"
    return ItemDecision(
        diff_id=item.diff_id,
        severity=RANK_SEVERITY[rank],
        label=label,
        rule_id=rule_id,
        reason=reason,
        escalated=escalated,
        note=note,
    )


def decide(diffs, rules, agent=None):
    with stage("ci.policy_gate", {"differences": len(diffs)}) as span:
        decision = decide_all(diffs, rules, agent)
        span.set_attribute("verdict", decision.verdict)
        span.set_attribute("fallback", decision.fallback)
    return decision


def decide_all(diffs, rules, agent):
    agent_status = "NOT_RUN"
    reviews = {}
    summary = ""
    if agent is not None:
        agent_status = agent.status
        summary = agent.summary
        for review in agent.reviews:
            reviews[review.diff_id] = review
    items = []
    top = 0
    for diff in diffs:
        item = decide_item(diff, rules, reviews.get(diff.diff_id))
        items.append(item)
        top = max(top, SEVERITY_RANK[item.severity])
    fallback = len(diffs) > 0 and agent_status != AGENT_DONE
    next_state = STATE_PUBLISHING
    if fallback and top < 2:
        next_state = STATE_FALLBACK_WARN
    return Decision(
        verdict=RANK_VERDICT[top],
        next_state=next_state,
        fallback=fallback,
        agent_status=agent_status,
        summary=summary,
        items=items,
    )


def render_decision(decision):
    lines = []
    lines.append("# Policy decision")
    lines.append("")
    lines.append("Verdict: " + decision.verdict)
    lines.append("")
    lines.append("Review status: " + decision.agent_status)
    if decision.fallback:
        lines.append("")
        lines.append("The review did not finish, so rules alone decided.")
    if decision.summary != "":
        lines.append("")
        lines.append(decision.summary)
    if len(decision.items) == 0:
        return "\n".join(lines) + "\n"
    lines.append("")
    lines.append("| ID | Severity | Review | Rule | Why | Review note |")
    lines.append("| --- | --- | --- | --- | --- | --- |")
    for item in decision.items:
        lines.append(decision_row(item))
    return "\n".join(lines) + "\n"


def decision_row(item):
    rule = item.rule_id
    if rule is None:
        rule = "-"
    cells = [
        item.diff_id,
        item.severity,
        item.label,
        rule,
        item.reason,
        item.note[:MAX_NOTE_CHARS],
    ]
    cleaned = []
    for cell in cells:
        cleaned.append(cell.replace("|", "/").replace("\n", " "))
    return "| " + " | ".join(cleaned) + " |"
