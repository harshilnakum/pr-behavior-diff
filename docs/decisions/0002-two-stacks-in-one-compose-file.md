# 0002: Two stacks in one Compose file, one Postgres each

## Decision

One Compose file defines env_old, env_new, db_old and db_new. Each service has its own Postgres. Both databases load the same seed file. Build sources come from OLD_SRC and NEW_SRC, which can point at two checkouts.

## Why

Separate databases mean a request to one stack cannot change the other. Timings stay fair, because the two stacks do not share a database server. The same seed means any difference in behavior comes from the code and not from the data. One file starts and stops both stacks with one command.

## Options considered

- Two Compose files on different ports. Cleaner isolation and easy to point at any git ref, but two files must be kept in sync.
- One Postgres with two databases. Lightest on memory, but a heavy query in one environment can slow the other and skew timings.

## Downside

Two Postgres containers use more memory. On an 8 GB laptop, the fallback is to run old, replay, tear it down, then run new. The Dockerfile installs development dependencies because the service dependencies sit in the development group, so the image is larger than it needs to be.
