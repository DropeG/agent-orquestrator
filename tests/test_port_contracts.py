from pathlib import Path

from agent_orchestrator.adapters.memory import (
    FrozenClock,
    InMemoryEventStore,
    InMemoryRunner,
    InMemoryTracker,
    InMemoryValidator,
    InMemoryWorkspace,
)
from agent_orchestrator.domain.models import (
    Checkpoint,
    Goal,
    GoalState,
    Issue,
    Project,
    RunnerRole,
)


async def test_memory_tracker_contract_is_scoped_and_idempotent() -> None:
    project = Project("zipp", Path("/repo"), "DropeG", "zipp", "main", eligible=True)
    issue = Issue(project.github_identity, 7, "Fix", "Body", frozenset({"agent:ready"}))
    tracker = InMemoryTracker((issue,))

    assert await tracker.find_ready_issue(project) == issue
    goal = Goal("zipp-7", "zipp", 7, GoalState.WORKING, "agent/zipp-7", Path("/work"))
    await tracker.publish_branch(goal, "publish-zipp-7")
    await tracker.publish_branch(goal, "publish-zipp-7")
    first_pr = await tracker.ensure_pull_request(goal, "Fix", "review", "pr-zipp-7")
    second_pr = await tracker.ensure_pull_request(goal, "Fix", "review", "pr-zipp-7")

    assert first_pr == second_pr
    assert [write.operation for write in tracker.writes] == ["publish-branch", "ensure-pr"]


async def test_memory_runner_contract_emits_role_scoped_events() -> None:
    runner = InMemoryRunner()
    goal = Goal("zipp-7", "zipp", 7, GoalState.WORKING, "agent/zipp-7", Path("/work"))

    session_id = await runner.start(goal, RunnerRole.LEAD, "do work", goal.workspace)
    events = [event async for event in runner.events(session_id)]
    result = await runner.resume(session_id, "continue")
    await runner.cancel(session_id)

    assert events[0].goal_id == goal.id
    assert result.completed
    assert runner.cancelled == [session_id]


async def test_memory_workspace_validator_clock_and_store_contracts() -> None:
    project = Project("zipp", Path("/repo"), "DropeG", "zipp", "main", eligible=True)
    workspace = InMemoryWorkspace(Path("/worktrees"))
    branch, path = await workspace.ensure(project, 7)
    repeated = await workspace.ensure(project, 7)
    goal = Goal("zipp-7", "zipp", 7, GoalState.WORKING, branch, path)

    assert repeated == (branch, path)
    assert await workspace.reconcile(goal)
    validator = InMemoryValidator()
    assert (await validator.validate(project, path))[0].exit_code == 0
    assert FrozenClock().now().tzinfo is not None

    store = InMemoryEventStore()
    checkpoint = Checkpoint(goal.id, "publish", "before", "key", {})
    await store.save_goal(goal)
    await store.checkpoint_before(checkpoint)
    await store.checkpoint_after(checkpoint)
    loaded = await store.active_goal()
    assert loaded == goal
    assert loaded is not goal
    assert await workspace.cleanup(goal) == (path,)
