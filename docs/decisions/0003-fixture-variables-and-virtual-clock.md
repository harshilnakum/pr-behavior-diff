# 0003: Saved variables in fixtures and a virtual clock

## Decision

Fixtures are JSON lines. A request can save a value from its response with a small path such as $.order_id. Later requests use {order_id} in the path, headers or body. Each environment keeps its own saved values. A fixture file is checked before it runs: bad JSON, unknown keys, duplicate request ids and variables used before they are saved all stop the load with the line number.

Every request carries an X-Test-Timestamp header from a virtual clock. The clock starts at a fixed time and moves forward after each request, by one second or by the request's own advance_seconds. Old and new environments each get their own clock with the same start, so they see identical times.

The engine sends requests one at a time, old environment first and then new. A refused connection, a timeout or a missing variable is recorded on that request and the replay goes on. An HTTP error status is a normal result, not an error.

## Why

The service makes random order ids, so the old and new environment can never share an id. Saved variables let one fixture file drive both. The check at load time catches a typo before a slow environment start.

Real time would put different timestamps in the old and new run and show up as false differences in every row. A virtual clock removes that noise at the source instead of hiding it later. Requests run one at a time so the database state is the same on both sides.

Keeping errors on the request lets the report say which request failed instead of losing the whole run.

## Options considered

- Make the sample service build ids from a seed. Simpler fixtures, but it only works for our service and not for the service of a real pull request.
- Refer to earlier requests by position. No names, but inserting a request breaks every later reference.
- Freeze the clock inside the service with a library. Works without a header, but needs a change in every service under test.
- Send requests in parallel. Faster, but order becomes random and so do the diffs.

## Downside

The virtual clock only helps if the service reads the header. A service that ignores it still uses real time, and the normalizer on Day 4 must mask those fields. Only top-level text in a path or body can use variables, and a literal curly brace pair with a name inside would be read as a variable. The path syntax supports keys and list positions only, with no filters. One request at a time means a long fixture file is slow.
