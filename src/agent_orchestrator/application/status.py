from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from agent_orchestrator.domain.models import Checkpoint, Goal


class StatusStore(Protocol):
    async def active_goal(self) -> Goal | None: ...

    async def latest_checkpoint(self, goal_id: str) -> Checkpoint | None: ...


@dataclass(frozen=True, slots=True)
class StatusSnapshot:
    goal: Goal | None
    checkpoint: Checkpoint | None


async def load_status(store: StatusStore) -> StatusSnapshot:
    goal = await store.active_goal()
    checkpoint = await store.latest_checkpoint(goal.id) if goal else None
    return StatusSnapshot(goal=goal, checkpoint=checkpoint)


def render_status(snapshot: StatusSnapshot) -> str:
    goal = snapshot.goal
    if goal is None:
        return "status: idle\nactive goal: none\n"

    lines = [
        f"status: {goal.state.value}",
        f"goal: {goal.id}",
        f"issue: #{goal.issue_number}",
        f"branch: {goal.branch}",
        f"workspace: {goal.workspace}",
        (
            f"pull request: #{goal.pull_request_number}"
            if goal.pull_request_number
            else "pull request: none"
        ),
        (
            f"runner: {goal.active_runner_role.value}"
            if goal.active_runner_role
            else "runner: none"
        ),
    ]
    if snapshot.checkpoint:
        checkpoint = snapshot.checkpoint
        lines.append(f"checkpoint: {checkpoint.operation}/{checkpoint.phase}")
    else:
        lines.append("checkpoint: none")
    return "\n".join(lines) + "\n"
