from datetime import UTC, datetime
from pathlib import Path

from agent_orchestrator.application.reconciliation import (
    ExternalSnapshot,
    RecoveryAction,
    branch_publish_key,
    pull_request_key,
    reconcile,
)
from agent_orchestrator.domain.models import Goal, GoalState

NOW = datetime(2026, 8, 29, tzinfo=UTC)


def goal(state: GoalState = GoalState.WORKING) -> Goal:
    return Goal(
        "zipp-42",
        "zipp",
        42,
        state,
        "agent/zipp-42",
        Path("/worktrees/zipp-42"),
        created_at=NOW,
        updated_at=NOW,
    )


def test_adopts_human_label_and_reuses_existing_branch_and_pr() -> None:
    decision = reconcile(
        goal(),
        ExternalSnapshot("agent:review", True, 91, False),
    )

    assert decision.goal.state is GoalState.REVIEW
    assert decision.goal.pull_request_number == 91
    assert decision.actions == (
        RecoveryAction.ADOPT_REMOTE_STATE,
        RecoveryAction.ATTACH_PULL_REQUEST,
        RecoveryAction.REUSE_BRANCH,
    )


def test_missing_container_is_recreated_for_same_goal_workspace() -> None:
    original = goal(GoalState.CHANGES_REQUESTED)
    decision = reconcile(
        original,
        ExternalSnapshot("agent:changes-requested", True, 91, False),
    )

    assert decision.goal.branch == original.branch
    assert decision.goal.workspace == original.workspace
    assert RecoveryAction.RECREATE_CONTAINER in decision.actions
    assert RecoveryAction.RESUME_GOAL in decision.actions


def test_completed_effects_prevent_duplicate_external_writes() -> None:
    original = goal(GoalState.REVIEW)
    completed = frozenset(
        {
            ("publish_branch", branch_publish_key(original)),
            ("ensure_pull_request", pull_request_key(original)),
        }
    )

    decision = reconcile(
        original,
        ExternalSnapshot("agent:review", False, None, False),
        completed,
    )

    assert RecoveryAction.PUBLISH_BRANCH not in decision.actions
    assert RecoveryAction.ENSURE_PULL_REQUEST not in decision.actions


def test_approved_label_releases_active_slot() -> None:
    decision = reconcile(
        goal(GoalState.REVIEW), ExternalSnapshot("agent:approved", True, 91, False)
    )

    assert decision.goal.state is GoalState.APPROVED
    assert RecoveryAction.RELEASE_ACTIVE_SLOT in decision.actions
