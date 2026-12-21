# 0006: Run record, idempotency and the read-only MCP tool server

## Decision

Each pull request head gets one row in a `runs` table, unique on repo, pull request number and head sha. The table is written with SQLAlchemy Core, so the tests use SQLite and real runs use Postgres. A run has a state (INIT, PROVISIONING, REPLAYING, DIFFING, INVESTIGATING, POLICY_GATE, FALLBACK_WARN, PUBLISHING, COMPLETED, INFRA_ERROR) and a verdict (PASS, WARN, FAIL). Allowed moves are listed in one dictionary, and every move is a compare-and-swap UPDATE on the current state, so two workers cannot both advance the same run. Artifacts such as the report are stored in `run_artifacts`, one per run and kind.

Starting a run tries to insert the row. If the insert hits the unique constraint, the existing row decides: a finished run is reused, a running one is reported as in progress, and a run in INFRA_ERROR may be retried. A retry clears the artifacts and adds one to the attempt counter. A run that finished with a verdict is never retried, because a new commit gets a new head sha and so a new run.

The MCP tool server uses the official `mcp` SDK over stdio. The SDK is version 2, where FastMCP is renamed to `MCPServer` (`mcp.server.mcpserver`). It offers exactly three tools, all marked read-only: `git_get_pr_context`, `git_get_file_diff` and `db_inspect_schema`. The Git tools read a `pr_event.json` file written by the workflow, so the server has no GitHub token and no network. Titles, bodies and patches are wrapped in `<untrusted_pr_content>` tags, and a closing tag inside the text is rewritten so it cannot end the wrapper early. Bodies are cut at 4,000 characters, file lists at 100 files and each diff page at 3,000 characters, with an offset to read on. The schema tool answers only for tables in the db rules, opens a read-only transaction on Postgres and returns columns, row counts and column differences. Errors are returned as `{"error": CODE, "message": ...}` so the model sees them and can recover.

## Why

The unique constraint is the only thing that is safe when two workflow runs start at the same time, so the database makes the decision and not application code. The model must never hold write credentials, so the tool server has none, and a test fails if a tool is added or renamed. Pull request text is written by the author and can contain instructions, so it is labeled as data.

## Options considered

- Postgres only for the run record: simpler, but every test would need a server.
- A GitHub token in the tool server for live file reads: more current data, but it breaks the no-credentials rule.
- Pinning `mcp<2` to keep FastMCP: works, but pins an old SDK for no gain.

## Weak spots

- No orchestrator drives the stored states yet. That arrives with the agent loop on Day 7.
- The Postgres paths run only where `TEST_DATABASE_URL` is set, so CI skips them.
- Two defensive checks (the path prefix check and the table name pattern) are covered by earlier checks, so removing either one does not fail a test.
