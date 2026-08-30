from pathlib import Path

import pytest

from agent_orchestrator.adapters.memory import (
    InMemoryEventStore,
    InMemoryRunner,
    InMemoryTracker,
    InMemoryValidator,
    InMemoryWorkspace,
)
from agent_orchestrator.application.supervisor import Supervisor, SupervisorPolicyError
from agent_orchestrator.domain.models import (
    GoalState,
    Issue,
    Project,
    RunnerEventKind,
    RunnerRole,
)


def project() -> Project:
    return Project(
        "zipp",
        Path("/repo/zipp"),
        "DropeG",
        "zipp",
        "main",
        eligible=True,
    )


def issue(number: int = 42) -> Issue:
    return Issue(
        "DropeG/zipp",
        number,
        "Improve checkout",
        "The checkout must remain responsive.",
        frozenset({"agent:ready"}),
    )


def harness(
    *issues: Issue,
) -> tuple[
    Supervisor,
    InMemoryTracker,
    InMemoryRunner,
    InMemoryWorkspace,
    InMemoryEventStore,
]:
    tracker = InMemoryTracker(issues)
    runner = InMemoryRunner()
    workspace = InMemoryWorkspace(Path("/worktrees"))
    store = InMemoryEventStore()
    supervisor = Supervisor(
        tracker=tracker,
        runner=runner,
        workspace=workspace,
        validator=InMemoryValidator(),
        event_store=store,
    )
    return supervisor, tracker, runner, workspace, store


async def test_end_to_end_ready_working_verified_review_approved() -> None:
    supervisor, tracker, runner, workspace, store = harness(issue())

    review = await supervisor.run_once(project())

    assert review.action == "review-ready"
    assert review.goal is not None
    assert review.goal.state is GoalState.REVIEW
    assert review.goal.pull_request_number == 1
    assert [invocation.role for invocation in runner.invocations] == [
        RunnerRole.LEAD,
        RunnerRole.VERIFIER,
    ]
    assert len({invocation.session_id for invocation in runner.invocations}) == 2
    assert workspace.ensure_calls == [("zipp", 42)]
    states = [snapshot.state for snapshot in store.goal_history]
    assert states.index(GoalState.READY) < states.index(GoalState.WORKING)
    assert states.index(GoalState.WORKING) < states.index(GoalState.VERIFIED)
    assert states.index(GoalState.VERIFIED) < states.index(GoalState.REVIEW)
    assert [write.operation for write in tracker.writes] == [
        "set-label",
        "publish-branch",
        "ensure-pr",
        "set-label",
    ]

    tracker.human_set_label("DropeG/zipp", 42, "agent:approved")
    approved = await supervisor.run_once(project())

    assert approved.action == "approved"
    assert approved.goal is not None
    assert approved.goal.state is GoalState.APPROVED
    assert await store.active_goal() is None
    assert all(write.operation not in {"merge", "close-issue"} for write in tracker.writes)


async def test_changes_requested_reuses_goal_branch_workspace_and_pull_request() -> None:
    supervisor, tracker, runner, workspace, _ = harness(issue())
    first = await supervisor.run_once(project())
    assert first.goal is not None
    identity = (
        first.goal.id,
        first.goal.branch,
        first.goal.workspace,
        first.goal.pull_request_number,
    )

    tracker.human_set_label(
        "DropeG/zipp",
        42,
        "agent:changes-requested",
        comment="Keep the original keyboard behavior.",
    )
    corrected = await supervisor.run_once(project())

    assert corrected.action == "review-ready"
    assert corrected.goal is not None
    assert (
        corrected.goal.id,
        corrected.goal.branch,
        corrected.goal.workspace,
        corrected.goal.pull_request_number,
    ) == identity
    assert workspace.ensure_calls == [("zipp", 42)]
    assert workspace.reconcile_calls == ["zipp-42"]
    assert len(runner.invocations) == 4
    assert "Keep the original keyboard behavior." in runner.invocations[2].prompt
    assert sum(write.operation == "ensure-pr" for write in tracker.writes) == 1


async def test_runner_requests_forbidden_actions_are_observed_but_never_executed() -> None:
    supervisor, tracker, runner, _, store = harness(issue())
    runner.script_completion(
        RunnerRole.LEAD,
        payload={
            "summary": "done",
            "requested_state": "approved",
            "requested_actions": ["merge", "close-issue", "delete-branch"],
        },
    )

    outcome = await supervisor.run_once(project())

    assert outcome.goal is not None and outcome.goal.state is GoalState.REVIEW
    events = await store.events_for("zipp-42")
    assert any(event.kind is RunnerEventKind.COMPLETED for event in events)
    assert all(
        write.operation not in {"merge", "close-issue", "delete-branch"} for write in tracker.writes
    )


async def test_active_goal_prevents_claiming_a_second_issue() -> None:
    supervisor, tracker, runner, workspace, _ = harness(issue(41), issue(42))
    first = await supervisor.run_once(project())
    assert first.goal is not None and first.goal.issue_number == 41

    second_attempt = await supervisor.run_once(project())

    assert second_attempt.action == "waiting-for-human"
    assert second_attempt.goal is not None and second_attempt.goal.issue_number == 41
    assert workspace.ensure_calls == [("zipp", 41)]
    assert len(runner.invocations) == 2
    untouched = await tracker.get_issue(project(), 42)
    assert untouched.labels == frozenset({"agent:ready"})


class OutOfScopeTracker(InMemoryTracker):
    async def find_ready_issue(self, selected_project: Project) -> Issue | None:
        return Issue(
            "attacker/other",
            99,
            "Escape",
            "Read another repository",
            frozenset({"agent:ready"}),
        )


async def test_supervisor_rejects_an_issue_from_another_repository() -> None:
    tracker = OutOfScopeTracker()
    supervisor = Supervisor(
        tracker=tracker,
        runner=InMemoryRunner(),
        workspace=InMemoryWorkspace(),
        validator=InMemoryValidator(),
        event_store=InMemoryEventStore(),
    )

    with pytest.raises(SupervisorPolicyError, match="outside"):
        await supervisor.run_once(project())

    assert tracker.writes == []


async def test_only_an_exclusive_ready_label_authorizes_a_new_goal() -> None:
    ambiguous = Issue(
        "DropeG/zipp",
        42,
        "Ambiguous",
        "Body",
        frozenset({"agent:ready", "agent:approved"}),
    )
    supervisor, _, runner, workspace, _ = harness(ambiguous)

    outcome = await supervisor.run_once(project())

    assert outcome.action == "idle"
    assert runner.invocations == []
    assert workspace.ensure_calls == []


async def test_supervisor_tracker_capability_rejects_human_only_labels() -> None:
    selected_project = project()
    tracker = InMemoryTracker((issue(),))

    for label in ("agent:ready", "agent:changes-requested", "agent:approved"):
        with pytest.raises(PermissionError, match="human label"):
            await tracker.set_operational_label(selected_project, 42, label)
