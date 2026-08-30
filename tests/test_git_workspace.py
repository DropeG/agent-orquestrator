from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from agent_orchestrator.adapters.git_workspace import GitWorkspace, WorkspaceSafetyError
from agent_orchestrator.domain.models import Goal, GoalState, Project


def git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ("git", "-C", str(cwd), *args),
        capture_output=True,
        text=True,
        check=True,
        shell=False,
    )


@pytest.fixture
def repository(tmp_path: Path) -> Path:
    path = tmp_path / "source"
    path.mkdir()
    git(path, "init", "-b", "main")
    git(path, "config", "user.name", "Sandbox Test")
    git(path, "config", "user.email", "sandbox@example.invalid")
    (path / "README.md").write_text("fixture\n")
    git(path, "add", "README.md")
    git(path, "commit", "-m", "fixture")
    return path.resolve()


def registered_project(repository: Path) -> Project:
    return Project("fixture", repository, "owner", "fixture", "main", eligible=True)


async def test_worktree_is_deterministic_and_reused(repository: Path, tmp_path: Path) -> None:
    manager = GitWorkspace(tmp_path / "worktrees")

    first = await manager.ensure(registered_project(repository), 17)
    second = await manager.ensure(registered_project(repository), 17)

    assert first == second
    assert first[0] == "agent/fixture/issue-17"
    assert first[1] == (tmp_path / "worktrees/fixture/issue-17").resolve()
    assert git(first[1], "rev-parse", "--abbrev-ref", "HEAD").stdout.strip() == first[0]
    assert await manager.reconcile(
        Goal("fixture-17", "fixture", 17, GoalState.WORKING, first[0], first[1])
    )


async def test_cleanup_removes_only_the_exact_clean_worktree(
    repository: Path,
    tmp_path: Path,
) -> None:
    manager = GitWorkspace(tmp_path / "worktrees")
    branch, workspace = await manager.ensure(registered_project(repository), 17)
    sibling_branch, sibling = await manager.ensure(registered_project(repository), 18)
    goal = Goal("fixture-17", "fixture", 17, GoalState.APPROVED, branch, workspace)

    removed = await manager.cleanup(goal)

    assert removed == (workspace,)
    assert not workspace.exists()
    assert sibling.exists()
    assert git(sibling, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip() == sibling_branch


async def test_cleanup_refuses_dirty_or_mismatched_targets(
    repository: Path,
    tmp_path: Path,
) -> None:
    manager = GitWorkspace(tmp_path / "worktrees")
    branch, workspace = await manager.ensure(registered_project(repository), 17)
    (workspace / "dirty.txt").write_text("retain me\n")
    dirty_goal = Goal("fixture-17", "fixture", 17, GoalState.WORKING, branch, workspace)

    with pytest.raises(WorkspaceSafetyError, match="uncommitted"):
        await manager.cleanup(dirty_goal)
    with pytest.raises(WorkspaceSafetyError, match="does not match"):
        await manager.cleanup(
            Goal("fixture-17", "fixture", 17, GoalState.WORKING, branch, tmp_path)
        )

    assert workspace.exists()


@pytest.mark.parametrize("broad", [Path("/"), Path.home(), Path.home().parent])
def test_workspace_root_rejects_broad_destructive_paths(broad: Path) -> None:
    with pytest.raises(WorkspaceSafetyError, match="too broad"):
        GitWorkspace(broad)


async def test_invalid_identity_cannot_escape_worktree_root(
    repository: Path,
    tmp_path: Path,
) -> None:
    manager = GitWorkspace(tmp_path / "worktrees")
    invalid = Project("../escape", repository, "owner", "fixture", "main", eligible=True)

    with pytest.raises(WorkspaceSafetyError, match="invalid project"):
        await manager.ensure(invalid, 1)
