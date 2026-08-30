from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from agent_orchestrator.adapters.codex import (
    CodexIsolationReport,
    CodexRunner,
    CodexRunnerBlocked,
    normalize_codex_event,
    probe_codex_isolation,
)
from agent_orchestrator.adapters.colima import SandboxResult
from agent_orchestrator.domain.models import Goal, GoalState, RunnerEventKind, RunnerRole


class FakeSandbox:
    def __init__(self, result: SandboxResult) -> None:
        self.result = result

    def execute(self, **_kwargs: Any) -> SandboxResult:
        return self.result


def test_probe_fails_closed_when_linux_namespace_is_unavailable() -> None:
    output = (
        '{"kind":"isolation_probe","payload":{"exit_code":1,'
        '"sandbox_result":null,"error_class":"linux_user_namespace_unavailable"}}\n'
    )
    fake = FakeSandbox(SandboxResult(("probe",), 2, output, ""))

    report = probe_codex_isolation(
        sandbox=fake,  # type: ignore[arg-type]
        image="runner:test",
        worktree=Path("/tmp/worktree"),
        runner_state=Path("/tmp/runtime"),
    )

    assert report == CodexIsolationReport(False, {}, "linux_user_namespace_unavailable")


def test_probe_requires_all_positive_and_negative_canaries() -> None:
    checks = {
        "workspace_read": True,
        "workspace_write": True,
        "runner_auth_read": False,
        "host_home_read": False,
        "docker_socket_present": False,
        "pid1_environment_read": False,
        "parent_environment_read": False,
        "github_environment_present": False,
        "openai_environment_present": False,
    }
    output = (
        '{"kind":"isolation_probe","payload":{"exit_code":0,"sandbox_result":'
        f"{json.dumps(checks)}" + "}}\n"
    )
    fake = FakeSandbox(SandboxResult(("probe",), 0, output, ""))

    report = probe_codex_isolation(
        sandbox=fake,  # type: ignore[arg-type]
        image="runner:test",
        worktree=Path("/tmp/worktree"),
        runner_state=Path("/tmp/runtime"),
    )

    assert report.passed
    assert report.blocker is None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ({"type": "thread_started"}, RunnerEventKind.LIFECYCLE),
        ({"type": "agent_message", "text": "ok"}, RunnerEventKind.MESSAGE),
        ({"type": "command_completed"}, RunnerEventKind.COMMAND),
        ({"type": "file_change"}, RunnerEventKind.TOOL),
        ({"type": "usage"}, RunnerEventKind.USAGE),
        ({"type": "turn_completed", "status": "completed"}, RunnerEventKind.COMPLETED),
        ({"type": "turn_completed", "status": "interrupted"}, RunnerEventKind.CANCELLED),
        ({"type": "turn_completed", "status": "failed"}, RunnerEventKind.FAILED),
    ],
)
def test_normalizes_worker_events(raw: dict[str, object], expected: RunnerEventKind) -> None:
    event = normalize_codex_event(
        raw, goal_id="zipp-42", session_id="session-1", role=RunnerRole.LEAD
    )

    assert event.kind is expected


def test_normalization_redacts_before_event_can_be_persisted() -> None:
    event = normalize_codex_event(
        {"type": "agent_message", "authorization": "short-secret"},
        goal_id="zipp-42",
        session_id="session-1",
        role=RunnerRole.LEAD,
    )

    assert event.payload["authorization"] == "[REDACTED]"


async def test_runner_start_resume_cancel_and_events_are_all_fail_closed() -> None:
    runner = CodexRunner(CodexIsolationReport(False, {}, "credential_boundary_failed"))
    goal = Goal(
        "zipp-42",
        "zipp",
        42,
        GoalState.WORKING,
        "agent/zipp-42",
        Path("/workspace"),
    )

    with pytest.raises(CodexRunnerBlocked, match="credential_boundary_failed"):
        await runner.start(goal, RunnerRole.LEAD, "harmless", goal.workspace)
    with pytest.raises(CodexRunnerBlocked, match="credential_boundary_failed"):
        await runner.resume("session-1", "continue")
    with pytest.raises(CodexRunnerBlocked, match="credential_boundary_failed"):
        await runner.cancel("session-1")
    stream: AsyncIterator[object] = runner.events("session-1")
    with pytest.raises(CodexRunnerBlocked, match="credential_boundary_failed"):
        await anext(stream)
