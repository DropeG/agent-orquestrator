from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest

from agent_orchestrator.adapters.sqlite.store import (
    ActiveGoalConflict,
    MissingBeforeCheckpoint,
    SQLiteEventStore,
)
from agent_orchestrator.domain.models import (
    Artifact,
    Checkpoint,
    Goal,
    GoalState,
    Project,
    RunnerEvent,
    RunnerEventKind,
    RunnerRole,
)

NOW = datetime(2026, 8, 29, 12, 0, tzinfo=UTC)


async def seed_goal(
    store: SQLiteEventStore,
    *,
    goal_id: str = "zipp-42",
    state: GoalState = GoalState.WORKING,
) -> Goal:
    await store.save_project(Project("zipp", Path("/repos/zipp"), "DropeG", "zipp", "main"))
    goal = Goal(
        goal_id,
        "zipp",
        int(goal_id.rsplit("-", maxsplit=1)[-1]),
        state,
        f"agent/{goal_id}",
        Path(f"/worktrees/{goal_id}"),
        created_at=NOW,
        updated_at=NOW,
    )
    await store.save_goal(goal)
    return goal


def test_applies_versioned_migration_and_creates_required_tables(tmp_path: Path) -> None:
    with SQLiteEventStore(tmp_path / "state.sqlite3") as store:
        tables = {
            row["name"]
            for row in store.raw_connection_for_tests().execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }

        assert store.schema_version == 1
        assert {
            "projects",
            "goals",
            "runner_sessions",
            "events",
            "checkpoints",
            "artifacts",
            "retries",
            "pilot_metrics",
        } <= tables


async def test_single_active_goal_constraint_is_transactional(tmp_path: Path) -> None:
    with SQLiteEventStore(tmp_path / "state.sqlite3") as store:
        first = await seed_goal(store)
        second = Goal(
            "zipp-43",
            "zipp",
            43,
            GoalState.READY,
            "agent/zipp-43",
            Path("/worktrees/zipp-43"),
            created_at=NOW,
            updated_at=NOW,
        )

        with pytest.raises(ActiveGoalConflict):
            await store.save_goal(second)

        assert (await store.active_goal()).id == first.id  # type: ignore[union-attr]
        count = store.raw_connection_for_tests().execute("SELECT COUNT(*) FROM goals").fetchone()[0]
        assert count == 1


async def test_events_are_redacted_bounded_and_append_only(tmp_path: Path) -> None:
    secret = "sk-proj-abcdefghijklmnopqrstuv"
    with SQLiteEventStore(tmp_path / "state.sqlite3") as store:
        goal = await seed_goal(store)
        event = RunnerEvent(
            goal.id,
            "session-1",
            RunnerRole.LEAD,
            RunnerEventKind.COMMAND,
            {"output": f"credential={secret}\n" + ("x" * 70_000), "api_key": "tiny-secret"},
            NOW,
        )

        await store.append(event)

        raw = store.raw_connection_for_tests().execute(
            "SELECT payload_json FROM events"
        ).fetchone()[0]
        assert secret not in raw
        assert "tiny-secret" not in raw
        assert "[REDACTED]" in raw
        assert "[TRUNCATED]" in raw
        persisted = (await store.events_for(goal.id))[0]
        assert persisted.payload["api_key"] == "[REDACTED]"

        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            store.raw_connection_for_tests().execute("UPDATE events SET kind = 'failed'")


async def test_checkpoints_require_before_and_are_idempotent(tmp_path: Path) -> None:
    with SQLiteEventStore(tmp_path / "state.sqlite3") as store:
        goal = await seed_goal(store)
        before = Checkpoint(goal.id, "publish_branch", "before", "publish-42", {}, NOW)
        after = Checkpoint(goal.id, "publish_branch", "after", "publish-42", {}, NOW)

        with pytest.raises(MissingBeforeCheckpoint):
            await store.checkpoint_after(after)

        await store.checkpoint_before(before)
        await store.checkpoint_before(before)
        await store.checkpoint_after(after)
        await store.checkpoint_after(after)

        rows = store.raw_connection_for_tests().execute(
            "SELECT phase FROM checkpoints ORDER BY sequence"
        ).fetchall()
        assert [row["phase"] for row in rows] == ["before", "after"]
        assert await store.completed_effects(goal.id) == frozenset(
            {("publish_branch", "publish-42")}
        )


async def test_persists_sessions_artifacts_retries_and_metrics(tmp_path: Path) -> None:
    with SQLiteEventStore(tmp_path / "state.sqlite3") as store:
        goal = await seed_goal(store)

        await store.register_session(
            session_id="session-1",
            goal_id=goal.id,
            role=RunnerRole.LEAD,
            provider="codex",
            state="running",
            provider_thread_id="thread-1",
            at=NOW,
        )
        await store.record_artifact(
            goal.id, Artifact("screenshot", Path("evidence/home.png"), "Safe preview"), at=NOW
        )
        await store.record_retry(
            goal_id=goal.id,
            operation="validate",
            attempt=1,
            blocker_signature="timeout",
            detail={"authorization": "must-not-persist"},
            at=NOW,
        )
        await store.record_metric(
            goal_id=goal.id, name="duration", value=12.5, unit="seconds", at=NOW
        )

        connection = store.raw_connection_for_tests()
        assert connection.execute("SELECT COUNT(*) FROM runner_sessions").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0] == 1
        retry = connection.execute("SELECT detail_json FROM retries").fetchone()[0]
        assert "must-not-persist" not in retry
        assert connection.execute("SELECT value FROM pilot_metrics").fetchone()[0] == 12.5

