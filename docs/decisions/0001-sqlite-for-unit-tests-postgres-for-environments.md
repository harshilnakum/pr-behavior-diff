# 0001: SQLite in unit tests, Postgres in the environments

## Decision

Unit tests run the sample service on SQLite files in a temp folder. The old and new environments run on Postgres in Docker Compose.

## Why

SQLite needs no server, so unit tests are fast and run the same on a laptop and in CI. Postgres is the database the behavior diff is built for, because later days read its row changes. The environments are where that matters, so they use the real thing.

## Options considered

- Postgres everywhere. One dialect, but every test needs a running container.
- SQLite everywhere. Simple, but the Postgres row-diff work could not be exercised.

## Downside

The two databases differ in small ways. A query can pass on SQLite and fail on Postgres. The CI job that starts both stacks and reads a seeded order covers the Postgres path, and more checks go there as the diff engine grows.
