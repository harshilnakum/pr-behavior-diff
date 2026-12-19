# 0004: Canonical bodies and a structural HTTP diff

## Decision

Before two responses are compared, each body is cleaned by a set of rules. Rules come from three settings: `ignore_json_paths`, `unordered_array_paths` and `mask_regex`.

- A path in `ignore_json_paths` is removed. Paths look like `$.order.trace` and may use `[*]` to cover every array element.
- An array at a path in `unordered_array_paths` is sorted by its compact JSON text, so its order never matters.
- Every string has the regex matches replaced by a tag. The defaults are `<uuid>` and `<iso8601>`. A config can replace the defaults or turn masking off with an empty table.
- Whole numbers written as floats become integers, so 2 and 2.0 are equal. Booleans stay booleans.

The diff walks two cleaned bodies together and produces one `DiffItem` per change. A key or element on one side only is `added` or `removed`. A different value or a different type is `modified`. A different HTTP status code is `status_changed`. A different transport error is a `modified` item on `<request_id> error`. Latency is never a difference.

The target of an item is the request id and a path, like `r05_refund $.status`, or `r05_refund http_status`. The request id is used because the real URL contains a random order id that differs between the two environments. Ids are numbered `HTTP-001`, `HTTP-002` and so on across the whole run.

For unordered arrays the diff does not compare by position. It counts equal elements on both sides and reports only the leftovers: elements only in old are `removed`, elements only in new are `added`. A changed element therefore shows up as one removal and one addition.

`DiffItem` is a Pydantic model, so layer and change type are checked, and the same model can be used later to validate the agent's JSON. This added `pydantic` as the first runtime dependency.

## Why

Without masking, every run would report differences for random ids and timestamps, and the gate would be noise. Sorting alone is not enough for arrays: inserting one element into a sorted list would shift every later position and report many false changes. Counting equal elements gives one clean item.

## Options considered

- Match array elements by a key field such as sku, which would report a changed quantity as one `modified` item. It needs a key for every array and fails when none exists.
- Plain dataclasses for `DiffItem`. Fewer dependencies, but no validation of agent output later.

## Downside

A changed element in an unordered array is two items, not one. Dict keys are never masked, so a response that uses an id as a key would differ. Masks are applied to every string, so a real value that looks like a UUID is hidden. Old and new values are copied whole, so a large removed object makes a large item, and the report will need a size cap before it goes to the agent. Only the HTTP layer exists. Postgres items come on Day 5.
