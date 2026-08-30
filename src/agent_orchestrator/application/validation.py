from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from agent_orchestrator.config.models import WorkflowCommand, WorkflowConfig
from agent_orchestrator.domain.models import CommandEvidence
from agent_orchestrator.observability import sanitize_for_storage


class CommandUnavailable(RuntimeError):
    """The declared command cannot be executed in the configured sandbox."""


@dataclass(frozen=True, slots=True)
class RawCommandResult:
    exit_code: int
    stdout: str = ""
    stderr: str = ""


class CommandExecutor(Protocol):
    async def execute(
        self, workspace: Path, command: WorkflowCommand
    ) -> RawCommandResult: ...


@dataclass(frozen=True, slots=True)
class ValidationReport:
    passed: bool
    required: tuple[CommandEvidence, ...]
    gaps: tuple[CommandEvidence, ...]

    @property
    def evidence(self) -> tuple[CommandEvidence, ...]:
        return self.required + self.gaps

    def correction_requirements(self) -> str:
        failures = [
            item
            for item in self.required
            if not item.available or item.exit_code != 0
        ]
        return "\n".join(
            f"- {item.command_id}: available={item.available}, exit={item.exit_code}\n"
            f"  {item.output}"
            for item in failures
        )


class DeterministicValidator:
    def __init__(self, executor: CommandExecutor) -> None:
        self._executor = executor

    async def validate(
        self,
        workflow: WorkflowConfig,
        workspace: Path,
        *,
        include_setup: bool = False,
    ) -> ValidationReport:
        commands = (
            (*workflow.setup.commands, *workflow.checks.required)
            if include_setup
            else workflow.checks.required
        )
        required = tuple(
            [
                await self._execute(workflow, workspace, command)
                for command in commands
            ]
        )
        gaps = tuple(
            CommandEvidence(
                command_id=f"unavailable-{capability}",
                command=(),
                exit_code=None,
                duration_seconds=0.0,
                output=f"{capability} is explicitly unavailable in the project workflow",
                available=False,
            )
            for capability in workflow.checks.unavailable
        )
        passed = bool(required) and all(
            item.available and item.exit_code == 0 for item in required
        )
        return ValidationReport(passed, required, gaps)

    async def _execute(
        self,
        workflow: WorkflowConfig,
        workspace: Path,
        command: WorkflowCommand,
    ) -> CommandEvidence:
        started = time.monotonic()
        available = True
        exit_code: int | None
        output: str
        try:
            async with asyncio.timeout(command.timeout_seconds):
                result = await self._executor.execute(workspace, command)
            exit_code = result.exit_code
            output = self._combine_output(result)
        except TimeoutError:
            exit_code = None
            output = f"command exceeded supervisor timeout of {command.timeout_seconds}s"
        except CommandUnavailable as error:
            exit_code = None
            available = False
            output = f"command unavailable: {error}"
        duration = time.monotonic() - started
        sanitized = sanitize_for_storage(
            output,
            limit_bytes=workflow.limits.max_output_bytes_per_command,
        )
        assert isinstance(sanitized, str)
        return CommandEvidence(
            command_id=command.id,
            command=self._render_command(command),
            exit_code=exit_code,
            duration_seconds=duration,
            output=sanitized,
            available=available,
        )

    @staticmethod
    def _combine_output(result: RawCommandResult) -> str:
        if result.stdout and result.stderr:
            return f"{result.stdout}\n[stderr]\n{result.stderr}"
        return result.stdout or result.stderr

    @staticmethod
    def _render_command(command: WorkflowCommand) -> tuple[str, ...]:
        if command.mode == "argv":
            return command.argv
        return (command.interpreter, "-c", command.script)
