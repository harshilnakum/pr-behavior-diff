# 0009: Tracing, the GitHub Action and the golden pull requests

## Decision

**Tracing.** OpenTelemetry is optional. Spans are off unless `OTEL_EXPORTER_OTLP_ENDPOINT` or `PR_BEHAVIOR_DIFF_TRACE_CONSOLE=1` is set. Each pipeline step is its own process, so the steps share one trace through the W3C `TRACEPARENT` variable. The Action creates the value once and exports it to later steps. The runner adds a root span `ci.run`. Under it sit `ci.provision`, `ci.replay`, `ci.diff`, `agent.investigate` (with `llm.completion` and `mcp.tool.<name>` children), `ci.policy_gate` and `ci.publish`. Attributes are counts, flags and the verdict. They never hold PR text, diff values or tool arguments. A tool span is named only for a tool the server really offers, never from text the model wrote.

**Action.** A composite action takes the URLs of an already running old build and new build. It does not build anything itself, so it works with any way of starting them. The repo's own workflow builds the old side from the base commit and the new side from the head, and then uses the action from the same checkout. Inputs reach the script through environment variables and never through the script text. The token and the model key are given to one step only. One command, `python -m pr_behavior_diff.ci`, runs health, replay, diff, review and publish in one process, so the order and the error handling are testable in Python. A failed health check, a bad fixtures file or a failed step is an infra error. It is posted as an error status and the exit code is 1. The pull request is not blamed.

**Pull request text.** A separate step reads the title, the body and up to 300 changed files from the GitHub API and writes the file the read-only tool server uses. The tool server still holds no token.

**Golden pull requests.** Twenty small edits to the sample service, five each for benign refactors, documented changes, silent regressions and misleading descriptions. They are written as edits in `evals/catalogue.py`. A generator turns them into patches and a manifest, and a test fails when the committed files drift. The ground truth is `should_block`, set by a person: regressions and misleading changes should block, the other two buckets should not. A harness applies each patch to a copy of the service, starts both builds, runs the same runner as the Action and records the difference count and the rules-only verdict in `expected.json`. A test replays all twenty and compares.

## Why

One trace per run is what makes a slow or failed run explainable. A trace id passed by environment variable is the same idea as a header between services. Keeping PR text out of attributes means turning tracing on cannot leak it to a collector. Running the real action script in a test catches mistakes that a YAML check cannot. Keeping infra errors apart from verdicts matters because a flaky container must never block a merge as if the code were wrong.

## Found while building

The golden pull requests found a real bug. The rule for amount fields matched the request id `r05_refund`, so a harmless new field in a refund response was a FAIL. Rules now match the field path only. The same suite also shows the limits of rules alone, listed below.

## Rules-only snapshot (no model)

Of the 10 pull requests that should block, 9 are FAIL and 1 (a date-only `created_at`) is WARN. Of the 10 that should not block, 9 are PASS or WARN and 1 is FAIL (a documented 409 to 422 change). One benign change (compact payment ids) shows 4 noisy differences because the default masks only hide ids with dashes. These are a snapshot of the current code, not a measured result. The model run comes on Day 10.

## Options considered

- Build both stacks inside the action: fewer inputs, but it would only work for Docker Compose projects.
- One span per HTTP request: more detail, far more data, and little use for a gate.
- Bash steps for each stage: no Python test could cover the order and the error handling.
- Real git branches for the golden pull requests: closer to a real pull request, but 20 branches are hard to review and keep in step with the service. Patches are small and checked by a test.

## Weak spots

- The OTLP exporter has never sent to a real collector. Only the in-memory exporter is tested.
- The Action ran once on GitHub for this repo's own pull request and posted a PASS. It has not run in another repo, and not with a model.
- Pull requests from forks are skipped, because the token is read-only there.
- The golden pull requests are all small edits to one file of one service. Real regressions are spread across files and layers.
- Documented changes still end as WARN or FAIL, because a review label can only make the verdict stricter. That is a choice from ADR 0007, and the suite now makes its cost visible.
- Fixture coverage decides everything. The idempotent cancel change shows zero differences because no recorded request cancels twice.
