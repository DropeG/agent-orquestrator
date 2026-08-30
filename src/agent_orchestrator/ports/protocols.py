from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from datetime import datetime
from pathlib import Path
from typing import Protocol

from agent_orchestrator.domain.models import (
    Checkpoint,
    CommandEvidence,
    Goal,
    Issue,
    Project,
    RunnerEvent,
    RunnerResult,
    RunnerRole,
)


class Tracker(Protocol):
    async def find_ready_issue(self, project: Project) -> Issue | None: ...

    async def get_issue(self, project: Project, issue_number: int) -> Issue: ...

    async def set_operational_label(
        self, project: Project, issue_number: int, label: str
    ) -> None: ...

    async def post_milestone(
        self, project: Project, issue_number: int, body: str, idempotency_key: str
    ) -> None: ...

    async def publish_branch(self, goal: Goal, idempotency_key: str) -> None: ...

    async def ensure_pull_request(
        self, goal: Goal, title: str, body: str, idempotency_key: str
    ) -> int: ...


class Runner(Protocol):
    async def start(
        self, goal: Goal, role: RunnerRole, prompt: str, workspace: Path
    ) -> str: ...

    def events(self, session_id: str) -> AsyncIterator[RunnerEvent]: ...

    async def resume(self, session_id: str, prompt: str) -> RunnerResult: ...

    async def cancel(self, session_id: str) -> None: ...


class Workspace(Protocol):
    async def ensure(self, project: Project, issue_number: int) -> tuple[str, Path]: ...

    async def reconcile(self, goal: Goal) -> bool: ...

    async def cleanup(self, goal: Goal) -> tuple[Path, ...]: ...


class Validator(Protocol):
    async def validate(self, project: Project, workspace: Path) -> Sequence[CommandEvidence]: ...


class Clock(Protocol):
    def now(self) -> datetime: ...


class EventStore(Protocol):
    async def append(self, event: RunnerEvent) -> None: ...

    async def checkpoint_before(self, checkpoint: Checkpoint) -> None: ...

    async def checkpoint_after(self, checkpoint: Checkpoint) -> None: ...

    async def save_goal(self, goal: Goal) -> None: ...

    async def active_goal(self) -> Goal | None: ...

    async def events_for(self, goal_id: str) -> Sequence[RunnerEvent]: ...

