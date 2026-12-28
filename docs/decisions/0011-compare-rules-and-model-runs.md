# 0011: Comparing the rules run with the model run

## Decision

**One command, two result files.** `python -m evals.compare` reads `evals/results/rules.json` and `evals/results/model.json` and prints one report. It has a table of precision, recall, F1, false positive rate and accuracy, a table of right answers for each bucket, a cost table (seconds, tokens, dollars), and three lists: pull requests the model fixed, pull requests the model broke, and pull requests wrong in both runs. `make compare` also writes `evals/results/compare.md`.

**Same pull requests or nothing.** The command refuses two runs that cover different pull requests. A comparison over different sets would be a wrong table.

**The lists matter more than the rates.** With 40 pull requests, one fixed or broken PR moves recall by 5 points (1 of 20). The "broken by the model" list is the honest check on a rate that went up.

## How to get the model column

This workspace cannot reach a model provider, so the model run has not happened. On a machine with a key in `.env`, run `make eval-model`, then `make compare`. The model run sends only the 40 synthetic pull requests in this repo. It does not send any private code.

## Measured

- 8 new tests, 723 in total with 3 skipped, `make check` passes.
- 6 hand-made bugs in the compare module. 5 were caught at once. The one that counted only blocked PRs as right in the bucket table survived, and a new test with passing PRs in a bucket catches it.

## Not done

- No model numbers. Every model figure in this repo is still missing.
- The compare report shows a single run. It does not show the spread between repeated runs. Model output varies, so the real report should come from at least 3 runs.
- Cost is read from the runner. The dollar figure depends on the price passed to `--price`.
