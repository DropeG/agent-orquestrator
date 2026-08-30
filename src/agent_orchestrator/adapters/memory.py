from __future__ import annotations

from collections import deque
from collections.abc import AsyncIterator, Sequence
from copy import deepcopy
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path

from agent_orchestrator.domain.models import (
    Checkpoint,
    CommandEvidence,
    Goal,
    GoalState,
    Issue,
    Project,
    RunnerEvent,
    RunnerEventKind,
    RunnerResult,
    RunnerRole,
)


@dataclass(frozen=True, slots=True)
class TrackerWrite:
    operation: str
    repository: str
    issue_number: int
    value: str
    idempotency_key: str | None = None


class InMemoryTracker:
    def __init__(self, issues: Sequence[Issue] = ()) -> None:
        self._issues = {(issue.repository.casefold(), issue.number): issue for issue in issues}
        self.writes: list[TrackerWrite] = []
        self._pull_requests: dict[tuple[str, int], int] = {}
        self._next_pr = 1
        self._seen_effects: set[str] = set()

    async def find_ready_issue(self, project: Project) -> Issue | None:
        candidates = [
            issue
            for (repository, _), issue in self._issues.items()
            if repository == project.github_identity.casefold()
            and issue.labels == frozenset({"agent:ready"})
        ]
        return min(candidates, key=lambda issue: issue.number, default=None)

    async def get_issue(self, project: Project, issue_number: int) -> Issue:
        return self._issues[(project.github_identity.casefold(), issue_number)]

    async def set_operational_label(
        self,
        project: Project,
        issue_number: int,
        label: str,
    ) -> None:
        if label in {"agent:ready", "agent:changes-requested", "agent:approved"}:
            raise PermissionError(f"supervisor cannot establish human label {label}")
        issue = await self.get_issue(project, issue_number)
        labels = {item for item in issue.labels if not item.startswith("agent:")}
        labels.add(label)
        self._issues[(project.github_identity.casefold(), issue_number)] = replace(
            issue, labels=frozenset(labels)
        )
        self.writes.append(TrackerWrite("set-label", project.github_identity, issue_number, label))

    async def post_milestone(
        self,
        project: Project,
        issue_number: int,
        body: str,
        idempotency_key: str,
    ) -> None:
        if idempotency_key in self._seen_effects:
            return
        self._seen_effects.add(idempotency_key)
        self.writes.append(
            TrackerWrite(
                "post-milestone",
                project.github_identity,
                issue_number,
                body,
                idempotency_key,
            )
        )

    async def publish_branch(self, goal: Goal, idempotency_key: str) -> None:
        if idempotency_key in self._seen_effects:
            return
        self._seen_effects.add(idempotency_key)
        self.writes.append(
            TrackerWrite(
                "publish-branch",
                goal.project_id,
                goal.issue_number,
                goal.branch,
                idempotency_key,
            )
        )

    async def ensure_pull_request(
        self,
        goal: Goal,
        title: str,
        body: str,
        idempotency_key: str,
    ) -> int:
        key = (goal.project_id, goal.issue_number)
        number = self._pull_requests.get(key)
        if number is None:
            number = self._next_pr
            self._next_pr += 1
            self._pull_requests[key] = number
        if idempotency_key not in self._seen_effects:
            self._seen_effects.add(idempotency_key)
            self.writes.append(
                TrackerWrite(
                    "ensure-pr", goal.project_id, goal.issue_number, title, idempotency_key
                )
            )
        return number

    def human_set_label(
        self,
        repository: str,
        issue_number: int,
        label: str,
        *,
        comment: str | None = None,
    ) -> None:
        if label not in {"agent:ready", "agent:changes-requested", "agent:approved"}:
            raise ValueError(f"not a human-controlled label: {label}")
        key = (repository.casefold(), issue_number)
        issue = self._issues[key]
        labels = {item for item in issue.labels if not item.startswith("agent:")}
        labels.add(label)
        comments = issue.comments + ((comment,) if comment is not None else ())
        self._issues[key] = replace(issue, labels=frozenset(labels), comments=comments)


@dataclass(frozen=True, slots=True)
class RunnerInvocation:
    session_id: str
    goal_id: str
    role: RunnerRole
    prompt: str
    workspace: Path


class InMemoryRunner:
    def __init__(self) -> None:
        self.invocations: list[RunnerInvocation] = []
        self.cancelled: list[str] = []
        self._events: dict[str, tuple[RunnerEvent, ...]] = {}
        self._scripted: dict[RunnerRole, deque[tuple[RunnerEventKind, dict[str, object]]]] = {
            RunnerRole.LEAD: deque(),
            RunnerRole.VERIFIER: deque(),
        }

    def script_completion(
        self,
        role: RunnerRole,
        *,
        payload: dict[str, object],
    ) -> None:
        self._scripted[role].append((RunnerEventKind.COMPLETED, payload))

    async def start(
        self,
        goal: Goal,
        role: RunnerRole,
        prompt: str,
        workspace: Path,
    ) -> str:
        session_id = f"{role}-{len(self.invocations) + 1}"
        self.invocations.append(RunnerInvocation(session_id, goal.id, role, prompt, workspace))
        if self._scripted[role]:
            kind, payload = self._scripted[role].popleft()
        elif role is RunnerRole.VERIFIER:
            kind, payload = (
                RunnerEventKind.COMPLETED,
                {
                    "passed": True,
                    "criterion_evidence": {},
                    "summary": "all criteria passed",
                },
            )
        else:
            kind, payload = RunnerEventKind.COMPLETED, {"summary": "implementation complete"}
        self._events[session_id] = (RunnerEvent(goal.id, session_id, role, kind, dict(payload)),)
        return session_id

    async def events(self, session_id: str) -> AsyncIterator[RunnerEvent]:
        for event in self._events[session_id]:
            yield event

    async def resume(self, session_id: str, prompt: str) -> RunnerResult:
        events = self._events[session_id]
        return RunnerResult(
            session_id, events[-1].kind is RunnerEventKind.COMPLETED, prompt, events
        )

    async def cancel(self, session_id: str) -> None:
        self.cancelled.append(session_id)


class InMemoryWorkspace:
    def __init__(self, root: Path = Path("/tmp/agent-orchestrator")) -> None:
        self.root = root
        self.handles: dict[tuple[str, int], tuple[str, Path]] = {}
        self.ensure_calls: list[tuple[str, int]] = []
        self.reconcile_calls: list[str] = []

    async def ensure(self, project: Project, issue_number: int) -> tuple[str, Path]:
        key = (project.id, issue_number)
        self.ensure_calls.append(key)
        if key not in self.handles:
            slug = project.id.lower().replace("_", "-")
            self.handles[key] = (
                f"agent/{slug}/issue-{issue_number}",
                self.root / f"{slug}-{issue_number}",
            )
        return self.handles[key]

    async def reconcile(self, goal: Goal) -> bool:
        self.reconcile_calls.append(goal.id)
        return self.handles.get((goal.project_id, goal.issue_number)) == (
            goal.branch,
            goal.workspace,
        )

    async def cleanup(self, goal: Goal) -> tuple[Path, ...]:
        handle = self.handles.pop((goal.project_id, goal.issue_number), None)
        return () if handle is None else (handle[1],)


class InMemoryValidator:
    def __init__(self, evidence: Sequence[CommandEvidence] | None = None) -> None:
        self.evidence = (
            tuple(evidence)
            if evidence is not None
            else (CommandEvidence("tests", ("pytest",), 0, 0.1, "passed"),)
        )
        self.calls: list[tuple[str, Path]] = []

    async def validate(self, project: Project, workspace: Path) -> Sequence[CommandEvidence]:
        self.calls.append((project.id, workspace))
        return self.evidence


class InMemoryEventStore:
    def __init__(self) -> None:
        self.goals: dict[str, Goal] = {}
        self.goal_history: list[Goal] = []
        self.runner_events: list[RunnerEvent] = []
        self.before_checkpoints: list[Checkpoint] = []
        self.after_checkpoints: list[Checkpoint] = []

    async def append(self, event: RunnerEvent) -> None:
        self.runner_events.append(deepcopy(event))

    async def checkpoint_before(self, checkpoint: Checkpoint) -> None:
        self.before_checkpoints.append(deepcopy(checkpoint))

    async def checkpoint_after(self, checkpoint: Checkpoint) -> None:
        self.after_checkpoints.append(deepcopy(checkpoint))

    async def save_goal(self, goal: Goal) -> None:
        snapshot = deepcopy(goal)
        self.goals[goal.id] = snapshot
        self.goal_history.append(deepcopy(snapshot))

    async def active_goal(self) -> Goal | None:
        active = [goal for goal in self.goals.values() if goal.state is not GoalState.APPROVED]
        if len(active) > 1:
            raise RuntimeError("single-goal invariant violated in event store")
        return deepcopy(active[0]) if active else None

    async def events_for(self, goal_id: str) -> Sequence[RunnerEvent]:
        return tuple(deepcopy(event) for event in self.runner_events if event.goal_id == goal_id)


@dataclass(slots=True)
class FrozenClock:
    instant: datetime = field(default_factory=lambda: datetime(2026, 1, 1, tzinfo=UTC))

    def now(self) -> datetime:
        return self.instant
