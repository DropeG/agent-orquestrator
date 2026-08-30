# Agent Orchestrator

Local, issue-driven orchestration for turning an explicitly authorized GitHub goal into an isolated, verified, review-ready pull request.

The MVP processes one goal at a time. GitHub is the human-visible control plane, SQLite stores recoverable execution state, and agent execution is isolated behind provider-neutral ports.

## Development

Requires Python 3.12 and [uv](https://docs.astral.sh/uv/).

```bash
uv sync --all-groups
uv run pytest
uv run ruff check .
uv run mypy src tests
```

The CLI is available as `uv run agent --help`.

