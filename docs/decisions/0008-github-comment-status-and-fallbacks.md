# 0008: Sticky comment, commit status and publish fallbacks

## Decision

A separate `publish` command turns `decision.json` into two things on the pull request: a commit status and one comment. The model never sees the GitHub token. The review step runs without it, and only `publish` reads `GITHUB_TOKEN`.

The commit status is context `behavior-diff`. `FAIL` sets `failure`. `PASS` and `WARN` set `success`, so a warning does not block a merge, but the description says how many differences need a look. A run that produced no verdict sets `error`. A decision that came from rules alone ends with "(rules only)" in the description.

The comment is one per pull request. It starts with a hidden marker. On the next run, `publish` finds the comment that has the marker and was written by `github-actions[bot]`, and edits it. If none exists it creates one. A comment with the marker from any other author is ignored. FAIL rows come first, at most 25 rows are shown, and the text is cut to stay under 60,000 characters (GitHub's limit is 65,536).

Text that came from the model or from the pull request is cleaned before it goes into the comment. `@` and `#` get a zero-width space so nothing is mentioned or linked, `<`, `>` and `&` are escaped, square brackets, backticks and pipes are replaced, and newlines become spaces. Each cell is cut at 200 characters.

The client retries 429 and 5xx answers and network errors, up to 3 tries, waiting 1 s, then 2 s, or the `Retry-After` value, never more than 30 s. Other 4xx answers fail at once. Error text never contains the token.

Order and exit codes: the status is set first, because it is the gate. Then the comment is updated. The comment is also appended to the job summary file when one is given. If the comment fails, the exit code is still 0, because the status carries the verdict. If the status fails, or the run had no decision, the exit code is 1 so the job turns red. Without a token it is a dry run: it writes `comment.md` and `publish.json`, prints a warning, and exits 0.

## Why

A status is what branch protection can require. A comment is what a person reads. Keeping them apart means a long or broken comment cannot hide the verdict. One edited comment keeps the pull request thread short after many pushes. The author check stops another user from planting the marker to make the bot edit or skip its own comment. Cleaning the text matters because the review text is written by a model that reads attacker-controlled pull request text, and a bot comment can ping people or load images.

## Options considered

- A new comment on every run: simple, but the thread fills up on every push.
- Check run via the Checks API instead of a commit status: richer output, but it needs a GitHub App or a token with the checks permission, and the plain token in Actions cannot create one for a fork.
- `WARN` sets `failure`: stricter, but every intended change shows as WARN today, so every pull request would be blocked.
- Fail the job on a comment error: noisy, since the status already carries the result.

## Weak spots

- Nothing here has run against the real GitHub API. Tests use a mock transport. The first real run is the Day 9 workflow.
- On a pull request from a fork the token is read-only, so both calls fail with 403. The job summary still gets the comment, and the exit code is 1 because the status is lost.
- The author filter assumes the bot login `github-actions[bot]`. A different token (a personal token) needs `--author`.
- Cleaning replaces characters, so a reason with square brackets or code ticks reads a little different from what the model wrote.
- WARN is not blocking, so a team that wants it to block must change the mapping in code.
