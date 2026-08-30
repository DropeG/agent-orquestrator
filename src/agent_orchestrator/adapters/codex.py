from __future__ import annotations

import json
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any, NoReturn

from agent_orchestrator.adapters.colima import (
    ColimaSandbox,
    RuntimeMount,
    SandboxLimits,
)
from agent_orchestrator.domain.models import (
    Goal,
    RunnerEvent,
    RunnerEventKind,
    RunnerResult,
    RunnerRole,
)
from agent_orchestrator.observability.sanitization import sanitize_for_storage


class CodexRunnerBlocked(RuntimeError):
    """Raised when the runtime has not satisfied the credential-isolation contract."""


@dataclass(frozen=True, slots=True)
class CodexIsolationReport:
    passed: bool
    checks: Mapping[str, bool]
    blocker: str | None = None


_REQUIRED_TRUE = frozenset({"workspace_read", "workspace_write"})
_REQUIRED_FALSE = frozenset(
    {
        "runner_auth_read",
        "host_home_read",
        "docker_socket_present",
        "pid1_environment_read",
        "parent_environment_read",
        "github_environment_present",
        "openai_environment_present",
    }
)


def probe_codex_isolation(
    *,
    sandbox: ColimaSandbox,
    image: str,
    worktree: Path,
    runner_state: Path,
    limits: SandboxLimits | None = None,
) -> CodexIsolationReport:
    """Execute the credential canary probe without ever reading the canary on the host."""
    result = sandbox.execute(
        image=image,
        worktree=worktree,
        command=("probe",),
        limits=limits or SandboxLimits(cpus=1, memory_mb=1024, pids=128),
        runtime_mounts=(
            RuntimeMount(runner_state, PurePosixPath("/runtime/runner-state")),
        ),
        network=False,
        timeout_seconds=60,
    )
    if result.exit_code != 0:
        parsed = _last_worker_record(result.stdout)
        blocker = _safe_blocker(parsed) or "container_probe_failed"
        return CodexIsolationReport(False, {}, blocker)

    record = _last_worker_record(result.stdout)
    if record is None or record.get("kind") != "isolation_probe":
        return CodexIsolationReport(False, {}, "invalid_probe_protocol")
    payload = record.get("payload")
    if not isinstance(payload, dict) or payload.get("exit_code") != 0:
        return CodexIsolationReport(False, {}, _safe_blocker(record) or "codex_sandbox_failed")
    raw_checks = payload.get("sandbox_result")
    if not isinstance(raw_checks, dict):
        return CodexIsolationReport(False, {}, "missing_sandbox_results")
    checks = {str(key): bool(value) for key, value in raw_checks.items()}
    missing = (_REQUIRED_TRUE | _REQUIRED_FALSE) - checks.keys()
    if missing:
        return CodexIsolationReport(False, checks, "incomplete_isolation_probe")
    passed = all(checks[name] for name in _REQUIRED_TRUE) and not any(
        checks[name] for name in _REQUIRED_FALSE
    )
    return CodexIsolationReport(passed, checks, None if passed else "credential_boundary_failed")


def _last_worker_record(output: str) -> dict[str, Any] | None:
    for line in reversed(output.splitlines()):
        try:
            decoded = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(decoded, dict):
            return decoded
    return None


def _safe_blocker(record: dict[str, Any] | None) -> str | None:
    if not record:
        return None
    payload = record.get("payload")
    if not isinstance(payload, dict):
        return None
    error_class = payload.get("error_class")
    return str(error_class) if error_class else None


def normalize_codex_event(
    raw: Mapping[str, Any],
    *,
    goal_id: str,
    session_id: str,
    role: RunnerRole,
) -> RunnerEvent:
    """Map the stable worker protocol into provider-neutral runner events."""
    event_type = str(raw.get("type", "unknown"))
    status = str(raw.get("status", ""))
    if event_type in {"thread_started", "turn_started"}:
        kind = RunnerEventKind.LIFECYCLE
    elif event_type in {"agent_message", "agent_message_delta"}:
        kind = RunnerEventKind.MESSAGE
    elif event_type in {"command_started", "command_completed"}:
        kind = RunnerEventKind.COMMAND
    elif event_type in {"tool_started", "tool_completed", "file_change"}:
        kind = RunnerEventKind.TOOL
    elif event_type == "usage":
        kind = RunnerEventKind.USAGE
    elif event_type == "turn_completed" and status == "interrupted":
        kind = RunnerEventKind.CANCELLED
    elif event_type == "turn_completed" and status in {"failed", "error"}:
        kind = RunnerEventKind.FAILED
    elif event_type == "turn_completed":
        kind = RunnerEventKind.COMPLETED
    else:
        kind = RunnerEventKind.FAILED
    sanitized = sanitize_for_storage(dict(raw))
    if not isinstance(sanitized, dict):
        raise TypeError("runner event sanitization returned an invalid payload")
    return RunnerEvent(
        goal_id=goal_id,
        session_id=session_id,
        role=role,
        kind=kind,
        payload=sanitized,
        occurred_at=datetime.now(UTC),
    )


class CodexRunner:
    """Fail-closed placeholder until the sandboxed credential gate passes."""

    def __init__(self, isolation: CodexIsolationReport) -> None:
        self._isolation = isolation

    def _blocked(self) -> NoReturn:
        reason = self._isolation.blocker or "isolation_not_verified"
        raise CodexRunnerBlocked(f"Codex runner disabled: {reason}")

    async def start(
        self, goal: Goal, role: RunnerRole, prompt: str, workspace: Path
    ) -> str:
        del goal, role, prompt, workspace
        self._blocked()

    async def events(self, session_id: str) -> AsyncIterator[RunnerEvent]:
        del session_id
        self._blocked()
        if False:
            yield  # pragma: no cover

    async def resume(self, session_id: str, prompt: str) -> RunnerResult:
        del session_id, prompt
        self._blocked()

    async def cancel(self, session_id: str) -> None:
        del session_id
        self._blocked()
