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
