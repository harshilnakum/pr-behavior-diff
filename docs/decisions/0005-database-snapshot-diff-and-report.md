# 0005: Database snapshot diff and the behavior diff report

## Decision

After the replay, the tool reads every monitored table from both databases and compares the rows. It does not use audit triggers. A table is monitored when it is listed in a JSON rules file (`env/db_rules.json` for the sample service). Each table has a `business_key`, which is a list of columns that identify a row, and optional `ignore_columns`.

Generated ids differ between the two environments, so rows are matched by business key and not by primary key. For the sample service the keys are: orders by `customer_id` and `created_at`, payments by `created_at` and `amount_cents`, ledger entries by `created_at` and `kind`. The virtual clock gives both environments the same timestamps, so these keys line up. Id columns are ignored.

For each matched row, every changed column is one `modified` item with a target like `orders[customer_id=c-100,created_at=...].status`. A row on one side only is one `removed` or `added` item holding the row without ignored columns. A column on one side only is also `removed` or `added`. Items are sorted by key and numbered `PG-001`, `PG-002` and so on.

The tool stops with an error when a key column is missing from a table, or when two rows in one environment share a key. A wrong match would hide real differences, so it fails instead of guessing.

`BehaviorDiffReport` has the status, the request count, a count per layer, all diff items and the LLM call count. With no items the status is `PASSED_NO_DIFF` and `llm_calls` is 0, so the later agent loop is never started for a clean run. The report is written as `report.json` for machines and `report.md` for the pull request comment.

## Why

A final-state snapshot works on both Postgres and SQLite, so the unit tests run the same code on a real file database. Matching by business key keeps field-level detail: a changed status is one item, not one removal and one addition. The JSON file keeps the full record and the Markdown file is short enough to read in a pull request.

## Options considered

- Audit triggers on each table, as in the first spec. They show every change to a row, not only the final state. They only work on Postgres and need trigger SQL in both init scripts. Left for a later day as a second capture source.
- Match by content and ignore ids. No config needed, but a changed row would show as a removal plus an addition.
- Match by primary key with an id map. Exact for orders, but payments and ledger rows have their own random ids.

## Downsides

- A snapshot only sees the final state. A row that is created and deleted during the replay is invisible, and a row changed twice shows one change.
- Business keys are chosen by hand. A bad key either fails fast or, worse, matches the wrong rows if it is unique but unstable.
- Database items do not know which request caused them, so `triggering_request_id` is `unattributed`.
- `sqlalchemy` and `psycopg` are now runtime dependencies, because the tool connects to the databases itself.
