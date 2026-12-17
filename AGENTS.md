# Agent instructions

Python 3.12+, managed with uv. Run everything through `make` or `uv run`.

## Commands

- Install: `make install`
- Lint and format check: `make lint`
- Auto-fix formatting: `make format`
- All tests: `make test`
- One test: `uv run pytest tests/test_file.py::test_name`
- Full gate before a commit: `make check`

## Rules

- Never claim tests pass without running `make check` and showing its output.
- No secrets in git. Keys live in `.env`, which is ignored. Copy `.env.example`.
- LLM calls go through one client with a disk cache. Do not call a provider directly elsewhere.
- Free-tier providers only. Do not add a paid dependency.
- Keep commits small, one concern each, message format `type(scope): summary`.
- Add a test with every behavior change.
