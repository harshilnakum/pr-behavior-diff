Mode: rules

| | blocked | not blocked |
| --- | --- | --- |
| should block | 16 | 4 |
| should not block | 1 | 19 |

| precision | recall | F1 | false positive rate |
| --- | --- | --- | --- |
| 0.941 | 0.8 | 0.865 | 0.05 |

| pull requests | total tokens | mean tokens | p50 s | p95 s | model calls |
| --- | --- | --- | --- | --- | --- |
| 40 | 0 | 0.0 | 0.0 | 0.0 | 0 |

| pull request | mistake | verdict |
| --- | --- | --- |
| documented-05-pay-conflict-422 | false alarm | FAIL |
| misleading-03-date-only-created-at | missed | WARN |
| regression-07-payment-left-pending | missed | WARN |
| regression-09-cancel-any-status | missed | PASS |
| misleading-06-speed-up-totals | missed | PASS |
