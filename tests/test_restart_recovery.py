from datetime import UTC, datetime
from pathlib import Path

from agent_orchestrator.adapters.sqlite.store import SQLiteEventStore
from agent_orchestrator.application.reconciliation import (
    ExternalSnapshot,
    RecoveryAction,
    branch_publish_key,
    pull_request_key,
    reconcile,
)
from agent_orchestrator.domain.models import Checkpoint, Goal, GoalState, Project

NOW = datetime(2026, 8, 29, 12, 0, tzinfo=UTC)


async def test_restart_after_publication_does_not_duplicate_branch_pr_or_goal(
    tmp_path: Path,
) -> None:
    database = tmp_path / "state.sqlite3"
    project = Project("zipp", Path("/repos/zipp"), "DropeG", "zipp", "main")
    goal = Goal(
        "zipp-42",
        "zipp",
        42,
        GoalState.REVIEW,
        "agent/zipp-42",
        Path("/worktrees/zipp-42"),
        pull_request_number=91,
        created_at=NOW,
        updated_at=NOW,
    )
    branch_key = branch_publish_key(goal)
    pr_key = pull_request_key(goal)

    with SQLiteEventStore(database) as first_process:
        await first_process.save_project(project)
        await first_process.save_goal(goal)
        await first_process.checkpoint_before(
            Checkpoint(goal.id, "publish_branch", "before", branch_key, {}, NOW)
        )
        await first_process.checkpoint_after(
            Checkpoint(goal.id, "publish_branch", "after", branch_key, {}, NOW)
        )
        await first_process.checkpoint_before(
            Checkpoint(goal.id, "ensure_pull_request", "before", pr_key, {}, NOW)
        )
        await first_process.checkpoint_after(
            Checkpoint(goal.id, "ensure_pull_request", "after", pr_key, {"pr": 91}, NOW)
        )

    with SQLiteEventStore(database) as restarted:
        recovered = await restarted.active_goal()
        assert recovered is not None
        completed = await restarted.completed_effects(recovered.id)
        decision = reconcile(
            recovered,
            ExternalSnapshot("agent:review", True, 91, False),
            completed,
        )
        await restarted.save_goal(decision.goal)

        assert RecoveryAction.PUBLISH_BRANCH not in decision.actions
        assert RecoveryAction.ENSURE_PULL_REQUEST not in decision.actions
        assert (
            restarted.raw_connection_for_tests().execute("SELECT COUNT(*) FROM goals").fetchone()[0]
            == 1
        )
