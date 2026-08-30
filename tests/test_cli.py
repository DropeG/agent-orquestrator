from pathlib import Path

from typer.testing import CliRunner

from agent_orchestrator.cli import app

runner = CliRunner()


def test_cli_help_lists_commands() -> None:
    result = runner.invoke(app, ["--help"])

    assert result.exit_code == 0
    for command in ("draft", "onboard", "run", "status", "review", "cleanup"):
        assert command in result.stdout


def test_cleanup_requires_explicit_discard() -> None:
    result = runner.invoke(app, ["cleanup", "42"])

    assert result.exit_code != 0
    assert "requires --discard" in result.output


def test_status_on_missing_database_is_idle_without_creating_it(tmp_path: Path) -> None:
    database = tmp_path / "missing.sqlite3"

    result = runner.invoke(app, ["status", "--database", str(database)])

    assert result.exit_code == 0
    assert result.stdout == "status: idle\nactive goal: none\n"
    assert not database.exists()
