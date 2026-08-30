from pathlib import Path

from agent_orchestrator.domain.models import Goal, GoalState, Project


def test_project_exposes_canonical_github_identity() -> None:
    project = Project("zipp", Path("/tmp/zipp"), "DropeG", "zipp", "main")

    assert project.github_identity == "DropeG/zipp"


def test_goal_starts_with_explicit_state() -> None:
    goal = Goal("zipp-42", "zipp", 42, GoalState.READY, "agent/42", Path("/tmp/42"))

    assert goal.state is GoalState.READY

