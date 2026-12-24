# Devlog

## Day 1, Dec 17

- Set up uv, ruff, pytest and CI.
- Built the sample order service with FastAPI: a health check and five order endpoints (create, get, pay, refund, cancel).
- Orders, payments and ledger entries sit in three tables. Pay and refund write a ledger entry in the same transaction.
- The service reads a test timestamp from a header, so a replay can fix the time.
- 12 tests cover the happy paths, bad input and conflicting state changes.
- Next: seed data, the two environments, and a health wait.

## Day 2, Dec 17

- Added a seed file with five orders that cover four statuses, with payments and ledger entries that agree.
- Added a Dockerfile and one Compose file that runs env_old and env_new. Each has its own Postgres loaded from the same seed.
- Added a health wait command that polls an endpoint until it returns 200 or a timeout passes.
- CI now starts both stacks and reads a seeded order from each.
- Next: the replay engine, fixtures and the virtual clock.

## Day 3, Dec 19

- Added the replay engine. It reads fixtures, sends each request to env_old and then env_new, and records status, body, latency and any error per request.
- Fixtures can save a value from a response and use it later as a variable. Each environment keeps its own values, since order ids are random.
- Added the virtual clock. Both environments get the same X-Test-Timestamp for the same request.
- Wrote 13 fixture requests that cover create, pay, refund, cancel, a missing order, a bad body and health.
- Tests start two real copies of the sample service on free ports. Identical code gives zero differences. A copy with refunds switched off shows up as a status difference on the refund request.
- The CI compose job now replays the fixtures against both stacks and checks for zero differences and zero errors. This could not run here because there is no Docker.
- 129 tests pass.
- Next: canonicalize the bodies and compute the structural diff.

## Day 4, Dec 20

- Added the canonicalizer: ignore paths with `[*]` wildcards, unordered arrays sorted by their JSON text, and regex masks for UUIDs and ISO timestamps.
- Added the structural HTTP diff. It produces `DiffItem` objects with ids like HTTP-001, a target made of the request id and a path, and a change type.
- Unordered arrays are compared by counting equal elements, so one inserted element is one difference and not a shifted list.
- `DiffItem` is a Pydantic model, so `pydantic` is now a runtime dependency.
- Added a small CLI, `python -m pr_behavior_diff.diff --pairs results.json`, and a CI step that diffs the two real stacks and expects zero differences.
- Moved the test server helper into `tests/live.py` so two test files share it.
- Live tests show that the same code gives zero differences, that the raw bodies do differ without the masks, and that the broken refund shows up as a status change.
- 211 tests pass. Breaking the masks fails 14 tests and removing the counting fails 2.
- Next: the Postgres audit diff, the report and the zero-diff shortcut.

## Day 5, Dec 20

- Added the database diff. It reads the monitored tables from both databases after the replay, matches rows by business key columns and reports field-level changes as `postgres` items (PG-001, ...). Ignored columns, a missing key column and duplicate keys are handled, and the last two stop the run with an error.
- Added `BehaviorDiffReport`. With zero differences it says `PASSED_NO_DIFF` with 0 LLM calls, so a clean run costs nothing.
- Added a report command that joins the HTTP and database diffs and writes `report.json` and `report.md`.
- Added `env/db_rules.json` with the keys for orders, payments and ledger entries. A live test replays all 13 fixtures against two copies of the service and finds identical tables.
- Exposed both Postgres databases on host ports and added a CI step that runs the report against them and expects `PASSED_NO_DIFF`. This could not run here because there is no Docker.
- `sqlalchemy` and `psycopg` moved from dev to runtime dependencies.
- 269 tests pass. Ignoring no columns fails 7 tests, skipping the duplicate-key check fails 2, and a report that always says DIFFS_FOUND fails 2.
- Next: the run record, idempotency checks and a read-only MCP server.

## Day 6, Dec 21

- Added the run record. One row per repo, pull request and head sha, unique in the database. A second start reuses the finished run, reports a running one, and retries only after INFRA_ERROR. State moves use compare-and-swap, and a thread race test checks that only one worker wins.
- Added the read-only MCP tool server with three tools: pull request context, one file diff page at a time, and table schema for both databases. It reads a saved `pr_event.json`, so it holds no GitHub token. PR text is wrapped as untrusted content.
- The `mcp` package is version 2, where FastMCP is now `MCPServer`. The server uses that name.
- A real stdio test starts the server as a child process and checks the exact tool names and read-only hints.
- 347 tests pass. Removing the compare-and-swap, the unique constraint or the finished-run branch fails tests. Removing the wrapper escaping, the body cut, or the monitored-table check also fails tests.
- Next: the agent loop, the budgets and the policy gate.

## Day 7, Dec 23

- Added the policy gate. Rules in `env/policy.json` set the severity of each difference. A review label can raise a severity by one step and can never lower it. With no differences the verdict is PASS and the model is never called.
- Added the chat client for OpenAI-compatible providers, with native tool calling, a token count from the provider or an estimate, and errors that never carry the API key.
- Added the review loop with four budgets (8 turns, 12 tool calls, 20,000 tokens, 90 seconds). Unknown tools, bad arguments, failing tools, huge results and bad answers are all handled without crashing the run.
- Added an MCP client that lists the tools of the read-only server, keeps only the three known names and starts the server without the model key.
- Added a review command that reads `report.json`, runs the review, applies the policy and writes `decision.json` and `decision.md`. Without model settings it falls back to rules only.
- A test starts the real tool server and drives it with a scripted model. A model that asks for a write tool gets an unknown tool error.
- Mutation checks: removing any budget check, the unknown tool check, the repair limit, the id filter, the wrapper escaping or the one step escalation fails a test.
- Next: the GitHub comment and status, the fallbacks and OpenTelemetry traces.

## Day 8, Dec 24

- Added the GitHub client. It retries 429 and 5xx with growing waits, honours Retry-After up to 30 seconds, and never puts the token in an error.
- Added the comment renderer. One sticky comment per pull request, found by a hidden marker and the bot login, FAIL rows first, 25 rows at most, cut to fit the size limit. Text from the model or the pull request has mentions, HTML, links and headings neutralized.
- Added the commit status mapping. FAIL gives failure, PASS and WARN give success, a missing verdict gives error, and rules-only decisions say so.
- Added the publish command. It sets the status first, then the comment, then appends to the job summary. A comment failure keeps exit code 0, a status failure gives 1, and no token means a dry run.
- Mutation checks: removing the author check, the marker check, the escaping steps, the retry code list, the wait cap, the row cut or the exit codes fails a test.
- Next: the GitHub Action, OpenTelemetry spans for the review run and the first 20 golden pull requests on Day 9.

