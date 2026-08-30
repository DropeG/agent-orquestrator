from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any


def utc_now() -> datetime:
    return datetime.now(UTC)


class GoalState(StrEnum):
    DRAFT = "draft"
    READY = "ready"
    WORKING = "working"
    BLOCKED = "blocked"
    VERIFIED = "verified"
    REVIEW = "review"
    CHANGES_REQUESTED = "changes-requested"
    APPROVED = "approved"


class RunnerRole(StrEnum):
    LEAD = "lead"
    VERIFIER = "verifier"


class RunnerEventKind(StrEnum):
    LIFECYCLE = "lifecycle"
    MESSAGE = "message"
    TOOL = "tool"
    COMMAND = "command"
    USAGE = "usage"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass(frozen=True, slots=True)
class Project:
    id: str
    local_path: Path
    github_owner: str
    github_name: str
    default_branch: str
    eligible: bool = False

    @property
    def github_identity(self) -> str:
        return f"{self.github_owner}/{self.github_name}"


@dataclass(frozen=True, slots=True)
class AcceptanceCriterion:
    id: str
    description: str


@dataclass(frozen=True, slots=True)
class Issue:
    repository: str
    number: int
    title: str
    body: str
    labels: frozenset[str]
    acceptance_criteria: tuple[AcceptanceCriterion, ...] = ()
    comments: tuple[str, ...] = ()


@dataclass(slots=True)
class Goal:
    id: str
    project_id: str
    issue_number: int
    state: GoalState
    branch: str
    workspace: Path
    pull_request_number: int | None = None
    active_runner_role: RunnerRole | None = None
    created_at: datetime = field(default_factory=utc_now)
    updated_at: datetime = field(default_factory=utc_now)


@dataclass(frozen=True, slots=True)
class RunnerEvent:
    goal_id: str
    session_id: str
    role: RunnerRole
    kind: RunnerEventKind
    payload: dict[str, Any]
    occurred_at: datetime = field(default_factory=utc_now)


@dataclass(frozen=True, slots=True)
class RunnerResult:
    session_id: str
    completed: bool
    summary: str
    events: tuple[RunnerEvent, ...] = ()


@dataclass(frozen=True, slots=True)
class CommandEvidence:
    command_id: str
    command: tuple[str, ...]
    exit_code: int | None
    duration_seconds: float
    output: str
    available: bool = True


@dataclass(frozen=True, slots=True)
class Artifact:
    kind: str
    path: Path
    description: str


@dataclass(frozen=True, slots=True)
class VerificationResult:
    passed: bool
    criterion_evidence: dict[str, tuple[str, ...]]
    findings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Blocker:
    signature: str
    reason: str
    question: str
    attempts: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Checkpoint:
    goal_id: str
    operation: str
    phase: str
    idempotency_key: str
    payload: dict[str, Any]
    created_at: datetime = field(default_factory=utc_now)


@dataclass(frozen=True, slots=True)
class ReviewPacket:
    goal: str
    scope: tuple[str, ...]
    changed_areas: tuple[str, ...]
    acceptance_trace: dict[str, tuple[str, ...]]
    commands: tuple[CommandEvidence, ...]
    artifacts: tuple[Artifact, ...]
    limitations: tuple[str, ...]
    human_steps: tuple[str, ...]

