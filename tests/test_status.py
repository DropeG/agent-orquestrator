from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from agent_orchestrator.adapters.sqlite.store import SQLiteEventStore
from agent_orchestrator.application.status import StatusSnapshot, load_status, render_status
from agent_orchestrator.domain.models import (
    Checkpoint,
    Goal,
    GoalState,
    Project,
    RunnerRole,
)

NOW = datetime(2026, 8, 29, 12, 0, tzinfo=UTC)
SNAPSHOTS = Path(__file__).with_name("snapshots")


@pytest.mark.parametrize("state", [GoalState.WORKING, GoalState.BLOCKED, GoalState.REVIEW])
def test_status_snapshots(state: GoalState) -> None:
    goal = Goal(
        "zipp-42",
        "zipp",
        42,
        state,
        "agent/zipp-42",
        Path("/worktrees/zipp-42"),
        pull_request_number=91 if state is GoalState.REVIEW else None,
        active_runner_role=RunnerRole.LEAD if state is GoalState.WORKING else None,
        created_at=NOW,
        updated_at=NOW,
    )
    checkpoint = Checkpoint(goal.id, "validate", "after", "validate-42", {}, NOW)

    actual = render_status(StatusSnapshot(goal, checkpoint))

    expected = (SNAPSHOTS / f"status-{state.value}.txt").read_text()
    assert actual == expected


def test_idle_status_snapshot() -> None:
    actual = render_status(StatusSnapshot(None, None))

    assert actual == (SNAPSHOTS / "status-idle.txt").read_text()


async def test_loads_status_from_persisted_goal_and_checkpoint(tmp_path: Path) -> None:
    with SQLiteEventStore(tmp_path / "state.sqlite3") as store:
        await store.save_project(Project("zipp", Path("/repos/zipp"), "DropeG", "zipp", "main"))
        goal = Goal(
            "zipp-42",
            "zipp",
            42,
            GoalState.WORKING,
            "agent/zipp-42",
            Path("/worktrees/zipp-42"),
            active_runner_role=RunnerRole.LEAD,
            created_at=NOW,
            updated_at=NOW,
        )
        await store.save_goal(goal)
        await store.checkpoint_before(
            Checkpoint(goal.id, "validate", "before", "validate-42", {}, NOW)
        )
        await store.checkpoint_after(
            Checkpoint(goal.id, "validate", "after", "validate-42", {}, NOW)
        )

        snapshot = await load_status(store)

        assert render_status(snapshot) == (SNAPSHOTS / "status-working.txt").read_text()
