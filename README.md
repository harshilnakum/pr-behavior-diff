# pr-behavior-diff

[![CI](https://github.com/harshilnakum/pr-behavior-diff/actions/workflows/ci.yml/badge.svg)](https://github.com/harshilnakum/pr-behavior-diff/actions/workflows/ci.yml)

Pre-merge behavior diff for backend services.

It replays the same recorded requests against the old and the new build of a service, compares the HTTP responses and the Postgres changes, and a bounded agent judges each difference against the pull request description. The result is posted back on the pull request as a pass, warn or fail.

## Status

In development. The first target is a sample order service and a set of golden pull requests to measure how well the gate catches silent regressions.

## License

MIT
