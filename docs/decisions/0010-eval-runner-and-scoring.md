# 0010: The eval runner and how the gate is scored

## Decision

**Ground truth.** Each golden pull request has `should_block`, set by a person when the edit was written. The gate "blocks" only when the verdict is FAIL. WARN and PASS both count as not blocked, because the commit status for WARN is success.

**Scores.** Counts of true and false positives and negatives, then precision, recall, F1 and the false positive rate. A rate with an empty denominator is `n/a`, never 0. Counts are also kept per bucket, and every wrong verdict is listed by name with the kind of mistake, `missed` or `false alarm`.

**Runner.** `python -m evals.runner` runs every golden pull request through the same `ci` command that the Action uses, with the title and body of the pull request passed in a file (`--pr-event`). It reads `decision.json` for the verdict, the model tokens, the model seconds and the number of model calls, and it measures the wall time of the whole run. It writes one JSON file and one Markdown file.

**Two modes.** `rules` hides the three model variables for the length of each run and puts them back after, so the rules-only number can never include a model by accident. `model` refuses to start unless `LLM_BASE_URL`, `LLM_API_KEY` and `LLM_MODEL` are set.

**Cost.** Tokens come from the provider when it reports them, and from an estimate when it does not. Dollars are tokens times a price per million tokens that the person passes with `--price`. The default is 0, because the free tiers cost nothing and a made-up price would be a made-up number.

## Why

A gate that blocks too often is switched off, and one that blocks too rarely is useless. Precision and the false positive rate show the first problem, and recall shows the second. WARN counts as not blocked so the score matches what a developer sees on the pull request. Hiding the model variables inside the runner is safer than trusting a person to unset them. Writing results to files that are committed means the README can quote a number that a command in this repo produces.

## Rules-only baseline (measured by `make eval-rules`, no model)

On 40 pull requests: 16 of 20 that should block are FAIL, 1 of 20 that should not block is FAIL. Precision 0.941, recall 0.8, F1 0.865, false positive rate 0.05. The 4 misses:

- `misleading-03-date-only-created-at` is WARN. Only the format of a timestamp changes.
- `regression-07-payment-left-pending` is WARN. A status value changes in one place.
- `regression-09-cancel-any-status` is PASS. The recorded requests never cancel a paid order.
- `misleading-06-speed-up-totals` is PASS. The recorded orders have totals that are already multiples of 10 cents.

The last two are gaps in the recorded requests. No rule or model can judge a difference that the replay never produced. The first two are where the model should help. The false alarm is `documented-05-pay-conflict-422`, a documented 409 to 422 change that the policy blocks on purpose.

## Not done yet

No model run exists. The free provider APIs were not called from this workspace, so the model column of the results table stays empty until the run on Day 11. Every test of the model path uses a scripted fake.

## Options considered

- Count WARN as blocked: simpler, but it does not match the commit status.
- A single accuracy number: hides which kind of mistake happens.
- Mock the model inside the runner for a "model" column: it would look like a result and be fiction.
- Price tokens with a built-in table: prices change and the free tiers have none.
