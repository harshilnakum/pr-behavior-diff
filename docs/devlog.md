# Devlog

## Day 1, Dec 17

- Set up uv, ruff, pytest and CI.
- Built the sample order service with FastAPI: a health check and five order endpoints (create, get, pay, refund, cancel).
- Orders, payments and ledger entries sit in three tables. Pay and refund write a ledger entry in the same transaction.
- The service reads a test timestamp from a header, so a replay can fix the time.
- 12 tests cover the happy paths, bad input and conflicting state changes.
- Next: seed data, the two environments, and a health wait.

## Day 2, Dec 17

- Added a seed file with five orders, one in each of four statuses, with payments and ledger entries that agree.
- Added a Dockerfile and one Compose file that runs env_old and env_new. Each has its own Postgres loaded from the same seed.
- Added a health wait command that polls an endpoint until it returns 200 or a timeout passes.
- CI now starts both stacks and reads a seeded order from each.
- Next: the replay engine, fixtures and the virtual clock.
