PRAGMA foreign_keys = ON;

CREATE TABLE projects (
    id TEXT PRIMARY KEY,
    local_path TEXT NOT NULL,
    github_owner TEXT NOT NULL,
    github_name TEXT NOT NULL,
    default_branch TEXT NOT NULL,
    eligible INTEGER NOT NULL DEFAULT 0 CHECK (eligible IN (0, 1)),
    UNIQUE (github_owner, github_name)
);

CREATE TABLE goals (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id),
    issue_number INTEGER NOT NULL CHECK (issue_number > 0),
    state TEXT NOT NULL,
    branch TEXT NOT NULL,
    workspace TEXT NOT NULL,
    pull_request_number INTEGER,
    active_runner_role TEXT,
    active INTEGER NOT NULL DEFAULT 0 CHECK (active IN (0, 1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (project_id, issue_number)
);

CREATE UNIQUE INDEX goals_single_active_slot
ON goals ((1)) WHERE active = 1;

CREATE TABLE runner_sessions (
    id TEXT PRIMARY KEY,
    goal_id TEXT NOT NULL REFERENCES goals(id),
    role TEXT NOT NULL,
    provider TEXT NOT NULL,
    provider_thread_id TEXT,
    state TEXT NOT NULL,
    started_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE events (
    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
    goal_id TEXT NOT NULL REFERENCES goals(id),
    session_id TEXT NOT NULL,
    role TEXT NOT NULL,
    kind TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    occurred_at TEXT NOT NULL
);

CREATE INDEX events_by_goal ON events(goal_id, sequence);

CREATE TABLE checkpoints (
    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
    goal_id TEXT NOT NULL REFERENCES goals(id),
    operation TEXT NOT NULL,
    phase TEXT NOT NULL CHECK (phase IN ('before', 'after')),
    idempotency_key TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (goal_id, operation, idempotency_key, phase)
);

CREATE INDEX checkpoints_by_goal ON checkpoints(goal_id, sequence);

CREATE TABLE artifacts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    goal_id TEXT NOT NULL REFERENCES goals(id),
    kind TEXT NOT NULL,
    path TEXT NOT NULL,
    description TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (goal_id, kind, path)
);

CREATE TABLE retries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    goal_id TEXT NOT NULL REFERENCES goals(id),
    operation TEXT NOT NULL,
    attempt INTEGER NOT NULL CHECK (attempt > 0),
    blocker_signature TEXT,
    detail_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (goal_id, operation, attempt)
);

CREATE TABLE pilot_metrics (
    goal_id TEXT NOT NULL REFERENCES goals(id),
    name TEXT NOT NULL,
    value REAL NOT NULL,
    unit TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    PRIMARY KEY (goal_id, name)
);

CREATE TRIGGER events_are_append_only_update
BEFORE UPDATE ON events BEGIN
    SELECT RAISE(ABORT, 'events are append-only');
END;

CREATE TRIGGER events_are_append_only_delete
BEFORE DELETE ON events BEGIN
    SELECT RAISE(ABORT, 'events are append-only');
END;

CREATE TRIGGER checkpoints_are_append_only_update
BEFORE UPDATE ON checkpoints BEGIN
    SELECT RAISE(ABORT, 'checkpoints are append-only');
END;

CREATE TRIGGER checkpoints_are_append_only_delete
BEFORE DELETE ON checkpoints BEGIN
    SELECT RAISE(ABORT, 'checkpoints are append-only');
END;

