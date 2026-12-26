BLOCKING = "FAIL"


class ScoreError(ValueError):
    pass


def is_blocked(verdict):
    return verdict == BLOCKING


def confusion(rows, verdicts):
    counts = {"tp": 0, "fp": 0, "fn": 0, "tn": 0}
    for row in rows:
        if row.id not in verdicts:
            raise ScoreError("no verdict for " + row.id)
        blocked = is_blocked(verdicts[row.id])
        if row.should_block and blocked:
            counts["tp"] += 1
        if row.should_block and not blocked:
            counts["fn"] += 1
        if not row.should_block and blocked:
            counts["fp"] += 1
        if not row.should_block and not blocked:
            counts["tn"] += 1
    return counts


def ratio(top, bottom):
    if bottom == 0:
        return None
    return round(top / bottom, 3)


def rates(counts):
    tp = counts["tp"]
    fp = counts["fp"]
    fn = counts["fn"]
    tn = counts["tn"]
    precision = ratio(tp, tp + fp)
    recall = ratio(tp, tp + fn)
    f1 = None
    if precision is not None and recall is not None and precision + recall > 0:
        f1 = round(2 * precision * recall / (precision + recall), 3)
    return {
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "false_positive_rate": ratio(fp, fp + tn),
        "accuracy": ratio(tp + tn, tp + fp + fn + tn),
    }


def by_bucket(rows, verdicts):
    groups = {}
    for row in rows:
        if row.bucket not in groups:
            groups[row.bucket] = []
        groups[row.bucket].append(row)
    result = {}
    for bucket in sorted(groups):
        counts = confusion(groups[bucket], verdicts)
        result[bucket] = counts
    return result


def misses(rows, verdicts):
    wrong = []
    for row in rows:
        blocked = is_blocked(verdicts[row.id])
        if blocked != row.should_block:
            kind = "missed"
            if blocked:
                kind = "false alarm"
            wrong.append({"id": row.id, "kind": kind, "verdict": verdicts[row.id]})
    return wrong


def score(rows, verdicts):
    counts = confusion(rows, verdicts)
    return {
        "counts": counts,
        "rates": rates(counts),
        "buckets": by_bucket(rows, verdicts),
        "misses": misses(rows, verdicts),
    }


def percentile(values, share):
    if len(values) == 0:
        return None
    ordered = sorted(values)
    pos = int(round(share * (len(ordered) - 1)))
    return ordered[pos]


def mean(values):
    if len(values) == 0:
        return None
    return round(sum(values) / len(values), 3)


def cost_summary(costs, price_per_million_tokens=0.0):
    tokens = []
    seconds = []
    calls = []
    for item in costs.values():
        tokens.append(item["tokens"])
        seconds.append(item["seconds"])
        calls.append(item["llm_calls"])
    total_tokens = sum(tokens)
    return {
        "prs": len(costs),
        "total_tokens": total_tokens,
        "mean_tokens": mean(tokens),
        "p95_tokens": percentile(tokens, 0.95),
        "mean_seconds": mean(seconds),
        "p50_seconds": percentile(seconds, 0.5),
        "p95_seconds": percentile(seconds, 0.95),
        "total_llm_calls": sum(calls),
        "usd": round(total_tokens * price_per_million_tokens / 1000000, 4),
    }
