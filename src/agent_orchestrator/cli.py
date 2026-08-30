from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Annotated

import typer

from agent_orchestrator.adapters.sqlite import SQLiteEventStore
from agent_orchestrator.application.status import StatusSnapshot, load_status, render_status

app = typer.Typer(
    name="agent",
    help="Turn authorized GitHub issues into verified, review-ready changes.",
    no_args_is_help=True,
)


@app.command()
def draft(
    goal: Annotated[str, typer.Argument(help="Informal outcome to turn into an issue draft")],
) -> None:
    """Draft an outcome-first issue without authorizing execution."""
    typer.echo(f"Draft intake is not configured yet: {goal}")


@app.command()
def onboard(
    repository: Annotated[Path, typer.Argument(exists=True, file_okay=False, resolve_path=True)],
) -> None:
    """Register and inspect a project before it can accept goals."""
    typer.echo(f"Onboarding is not configured yet: {repository}")


@app.command("run")
def run_goal() -> None:
    """Process the single eligible authorized goal."""
    typer.echo("No runtime has been configured yet.")


@app.command()
def status(
    database: Annotated[
        Path | None,
        typer.Option("--database", help="SQLite state path (defaults to the user state dir)"),
    ] = None,
) -> None:
    """Show concise local state without mutating GitHub."""
    selected = database or _default_database_path()
    if not selected.exists():
        typer.echo(render_status(StatusSnapshot(None, None)), nl=False)
        return
    with SQLiteEventStore(selected) as store:
        snapshot = asyncio.run(load_status(store))
    typer.echo(render_status(snapshot), nl=False)


@app.command()
def review(
    issue: Annotated[int, typer.Argument(min=1, help="Issue number")],
) -> None:
    """Restore the retained review environment for an issue."""
    typer.echo(f"Review environment is not configured yet for issue #{issue}.")


@app.command()
def cleanup(
    issue: Annotated[int, typer.Argument(min=1, help="Exact issue number to clean")],
    discard: Annotated[
        bool,
        typer.Option("--discard", help="Confirm removal of disposable resources"),
    ] = False,
) -> None:
    """Clean only an explicitly targeted goal's disposable resources."""
    if not discard:
        raise typer.BadParameter("cleanup requires --discard")
    typer.echo(f"Cleanup is not configured yet for issue #{issue}.")


def _default_database_path() -> Path:
    configured = os.environ.get("XDG_STATE_HOME")
    root = Path(configured).expanduser() if configured else Path.home() / ".local" / "state"
    return root / "agent-orchestrator" / "state.sqlite3"


if __name__ == "__main__":
    app()
