from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path
from typing import Any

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
from agent_orchestrator.observability.sanitization import sanitize_for_storage


class ActiveGoalConflict(RuntimeError):
    """Raised when a second goal attempts to acquire the single active slot."""


class MissingBeforeCheckpoint(RuntimeError):
    """Raised when an external effect is marked complete without a before record."""


_ACTIVE_STATES = {
    GoalState.READY,
    GoalState.WORKING,
    GoalState.BLOCKED,
    GoalState.VERIFIED,
    GoalState.REVIEW,
    GoalState.CHANGES_REQUESTED,
}


def _timestamp(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat()


def _datetime(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _json(value: Any) -> str:
    sanitized = sanitize_for_storage(value)
    return json.dumps(sanitized, ensure_ascii=False, sort_keys=True, default=str)


def _safe_text(value: str) -> str:
    sanitized = sanitize_for_storage(value)
    if not isinstance(sanitized, str):
        raise TypeError("text sanitization returned a non-text value")
    return sanitized


class SQLiteEventStore:
    """Durable local state with append-only observations and effect checkpoints."""

    def __init__(self, database: str | Path) -> None:
        self.database = Path(database) if database != ":memory:" else None
        target = str(database)
        if self.database is not None:
            self.database.parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(target, isolation_level=None, check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._connection.execute("PRAGMA busy_timeout = 5000")
        if target != ":memory:":
            self._connection.execute("PRAGMA journal_mode = WAL")
            self._connection.execute("PRAGMA synchronous = FULL")
        self._lock = threading.RLock()
        self._migrate()

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def __enter__(self) -> SQLiteEventStore:
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                yield self._connection
            except BaseException:
                self._connection.execute("ROLLBACK")
                raise
            else:
                self._connection.execute("COMMIT")

    def _migrate(self) -> None:
        with self._lock:
            self._connection.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations "
                "(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
            )
            applied = {
                int(row["version"])
                for row in self._connection.execute("SELECT version FROM schema_migrations")
            }
            migration_root = resources.files("agent_orchestrator.adapters.sqlite.migrations")
            migrations = sorted(
                (item for item in migration_root.iterdir() if item.name.endswith(".sql")),
                key=lambda item: item.name,
            )
            for migration in migrations:
                version = int(migration.name.split("_", maxsplit=1)[0])
                if version in applied:
                    continue
                sql = migration.read_text(encoding="utf-8")
                applied_at = _timestamp(datetime.now(UTC)).replace("'", "''")
                script = (
                    "BEGIN IMMEDIATE;\n"
                    f"{sql}\n"
                    "INSERT INTO schema_migrations(version, applied_at) "
                    f"VALUES ({version}, '{applied_at}');\n"
                    "COMMIT;"
                )
                try:
                    self._connection.executescript(script)
                except BaseException:
                    if self._connection.in_transaction:
                        self._connection.execute("ROLLBACK")
                    raise

    @property
    def schema_version(self) -> int:
        row = self._connection.execute(
            "SELECT COALESCE(MAX(version), 0) AS version FROM schema_migrations"
        ).fetchone()
        return int(row["version"])

    async def save_project(self, project: Project) -> None:
        with self._transaction() as connection:
            connection.execute(
                """
                INSERT INTO projects(
                    id, local_path, github_owner, github_name, default_branch, eligible
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    local_path = excluded.local_path,
                    github_owner = excluded.github_owner,
                    github_name = excluded.github_name,
                    default_branch = excluded.default_branch,
                    eligible = excluded.eligible
                """,
                (
                    project.id,
                    str(project.local_path),
                    project.github_owner,
                    project.github_name,
                    project.default_branch,
                    int(project.eligible),
                ),
            )

    async def save_goal(self, goal: Goal) -> None:
        active = int(goal.state in _ACTIVE_STATES)
        try:
            with self._transaction() as connection:
                connection.execute(
                    """
                    INSERT INTO goals(
                        id, project_id, issue_number, state, branch, workspace,
                        pull_request_number, active_runner_role, active, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        project_id = excluded.project_id,
                        issue_number = excluded.issue_number,
                        state = excluded.state,
                        branch = excluded.branch,
                        workspace = excluded.workspace,
                        pull_request_number = excluded.pull_request_number,
                        active_runner_role = excluded.active_runner_role,
                        active = excluded.active,
                        updated_at = excluded.updated_at
                    """,
                    (
                        goal.id,
                        goal.project_id,
                        goal.issue_number,
                        goal.state.value,
                        goal.branch,
                        str(goal.workspace),
                        goal.pull_request_number,
                        goal.active_runner_role.value if goal.active_runner_role else None,
                        active,
                        _timestamp(goal.created_at),
                        _timestamp(goal.updated_at),
                    ),
                )
        except sqlite3.IntegrityError as error:
            if "goals_single_active_slot" in str(error):
                raise ActiveGoalConflict("another goal already owns the active slot") from error
            raise

    async def get_goal(self, goal_id: str) -> Goal | None:
        row = self._connection.execute("SELECT * FROM goals WHERE id = ?", (goal_id,)).fetchone()
        return self._goal_from_row(row) if row else None

    async def active_goal(self) -> Goal | None:
        row = self._connection.execute("SELECT * FROM goals WHERE active = 1").fetchone()
        return self._goal_from_row(row) if row else None

    @staticmethod
    def _goal_from_row(row: sqlite3.Row) -> Goal:
        role = RunnerRole(row["active_runner_role"]) if row["active_runner_role"] else None
        return Goal(
            id=str(row["id"]),
            project_id=str(row["project_id"]),
            issue_number=int(row["issue_number"]),
            state=GoalState(row["state"]),
            branch=str(row["branch"]),
            workspace=Path(row["workspace"]),
            pull_request_number=row["pull_request_number"],
            active_runner_role=role,
            created_at=_datetime(row["created_at"]),
            updated_at=_datetime(row["updated_at"]),
        )

    async def register_session(
        self,
        *,
        session_id: str,
        goal_id: str,
        role: RunnerRole,
        provider: str,
        state: str,
        provider_thread_id: str | None = None,
        at: datetime | None = None,
    ) -> None:
        timestamp = _timestamp(at or datetime.now(UTC))
        with self._transaction() as connection:
            connection.execute(
                """
                INSERT INTO runner_sessions(
                    id, goal_id, role, provider, provider_thread_id, state, started_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    provider_thread_id = excluded.provider_thread_id,
                    state = excluded.state,
                    updated_at = excluded.updated_at
                """,
                (
                    session_id,
                    goal_id,
                    role.value,
                    provider,
                    provider_thread_id,
                    state,
                    timestamp,
                    timestamp,
                ),
            )

    async def append(self, event: RunnerEvent) -> None:
        with self._transaction() as connection:
            connection.execute(
                """
                INSERT INTO events(goal_id, session_id, role, kind, payload_json, occurred_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    event.goal_id,
                    event.session_id,
                    event.role.value,
                    event.kind.value,
                    _json(event.payload),
                    _timestamp(event.occurred_at),
                ),
            )

    async def events_for(self, goal_id: str) -> Sequence[RunnerEvent]:
        rows = self._connection.execute(
            "SELECT * FROM events WHERE goal_id = ? ORDER BY sequence", (goal_id,)
        ).fetchall()
        return tuple(
            RunnerEvent(
                goal_id=str(row["goal_id"]),
                session_id=str(row["session_id"]),
                role=RunnerRole(row["role"]),
                kind=RunnerEventKind(row["kind"]),
                payload=json.loads(row["payload_json"]),
                occurred_at=_datetime(row["occurred_at"]),
            )
            for row in rows
        )

    async def checkpoint_before(self, checkpoint: Checkpoint) -> None:
        await self._insert_checkpoint(checkpoint, expected_phase="before")

    async def checkpoint_after(self, checkpoint: Checkpoint) -> None:
        if checkpoint.phase != "after":
            raise ValueError("checkpoint_after requires phase='after'")
        with self._transaction() as connection:
            before = connection.execute(
                """
                SELECT 1 FROM checkpoints
                WHERE goal_id = ? AND operation = ? AND idempotency_key = ? AND phase = 'before'
                """,
                (checkpoint.goal_id, checkpoint.operation, checkpoint.idempotency_key),
            ).fetchone()
            if before is None:
                raise MissingBeforeCheckpoint(
                    "an external effect cannot complete without a durable before checkpoint"
                )
            connection.execute(
                """
                INSERT OR IGNORE INTO checkpoints(
                    goal_id, operation, phase, idempotency_key, payload_json, created_at
                ) VALUES (?, ?, 'after', ?, ?, ?)
                """,
                (
                    checkpoint.goal_id,
                    checkpoint.operation,
                    checkpoint.idempotency_key,
                    _json(checkpoint.payload),
                    _timestamp(checkpoint.created_at),
                ),
            )

    async def _insert_checkpoint(self, checkpoint: Checkpoint, *, expected_phase: str) -> None:
        if checkpoint.phase != expected_phase:
            raise ValueError(f"checkpoint requires phase={expected_phase!r}")
        with self._transaction() as connection:
            connection.execute(
                """
                INSERT OR IGNORE INTO checkpoints(
                    goal_id, operation, phase, idempotency_key, payload_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    checkpoint.goal_id,
                    checkpoint.operation,
                    checkpoint.phase,
                    checkpoint.idempotency_key,
                    _json(checkpoint.payload),
                    _timestamp(checkpoint.created_at),
                ),
            )

    async def completed_effects(self, goal_id: str) -> frozenset[tuple[str, str]]:
        rows = self._connection.execute(
            """
            SELECT operation, idempotency_key FROM checkpoints
            WHERE goal_id = ? AND phase = 'after'
            """,
            (goal_id,),
        ).fetchall()
        return frozenset((str(row["operation"]), str(row["idempotency_key"])) for row in rows)

    async def latest_checkpoint(self, goal_id: str) -> Checkpoint | None:
        row = self._connection.execute(
            "SELECT * FROM checkpoints WHERE goal_id = ? ORDER BY sequence DESC LIMIT 1",
            (goal_id,),
        ).fetchone()
        if row is None:
            return None
        return Checkpoint(
            goal_id=str(row["goal_id"]),
            operation=str(row["operation"]),
            phase=str(row["phase"]),
            idempotency_key=str(row["idempotency_key"]),
            payload=json.loads(row["payload_json"]),
            created_at=_datetime(row["created_at"]),
        )

    async def record_artifact(
        self, goal_id: str, artifact: Artifact, *, at: datetime | None = None
    ) -> None:
        with self._transaction() as connection:
            connection.execute(
                """
                INSERT OR IGNORE INTO artifacts(goal_id, kind, path, description, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    goal_id,
                    artifact.kind,
                    str(artifact.path),
                    _safe_text(artifact.description),
                    _timestamp(at or datetime.now(UTC)),
                ),
            )

    async def record_retry(
        self,
        *,
        goal_id: str,
        operation: str,
        attempt: int,
        blocker_signature: str | None,
        detail: dict[str, Any],
        at: datetime | None = None,
    ) -> None:
        with self._transaction() as connection:
            connection.execute(
                """
                INSERT OR IGNORE INTO retries(
                    goal_id, operation, attempt, blocker_signature, detail_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    goal_id,
                    operation,
                    attempt,
                    _safe_text(blocker_signature) if blocker_signature else None,
                    _json(detail),
                    _timestamp(at or datetime.now(UTC)),
                ),
            )

    async def record_metric(
        self,
        *,
        goal_id: str,
        name: str,
        value: float,
        unit: str,
        at: datetime | None = None,
    ) -> None:
        with self._transaction() as connection:
            connection.execute(
                """
                INSERT INTO pilot_metrics(goal_id, name, value, unit, recorded_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(goal_id, name) DO UPDATE SET
                    value = excluded.value,
                    unit = excluded.unit,
                    recorded_at = excluded.recorded_at
                """,
                (goal_id, name, value, unit, _timestamp(at or datetime.now(UTC))),
            )

    def raw_connection_for_tests(self) -> sqlite3.Connection:
        """Expose the connection only for adapter invariant tests."""
        return self._connection
