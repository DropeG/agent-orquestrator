from __future__ import annotations

from dataclasses import dataclass, replace
from enum import StrEnum

from agent_orchestrator.domain.models import Goal, GoalState


class RecoveryAction(StrEnum):
    ADOPT_REMOTE_STATE = "adopt-remote-state"
    ENSURE_BRANCH = "ensure-branch"
    REUSE_BRANCH = "reuse-branch"
    PUBLISH_BRANCH = "publish-branch"
    RECREATE_CONTAINER = "recreate-container"
    ATTACH_PULL_REQUEST = "attach-pull-request"
    ENSURE_PULL_REQUEST = "ensure-pull-request"
    RESUME_GOAL = "resume-goal"
    RELEASE_ACTIVE_SLOT = "release-active-slot"


_LABEL_STATES = {
    "agent:ready": GoalState.READY,
    "agent:working": GoalState.WORKING,
    "agent:blocked": GoalState.BLOCKED,
    "agent:review": GoalState.REVIEW,
    "agent:changes-requested": GoalState.CHANGES_REQUESTED,
    "agent:approved": GoalState.APPROVED,
}


@dataclass(frozen=True, slots=True)
class ExternalSnapshot:
    lifecycle_label: str
    branch_exists: bool
    pull_request_number: int | None
    container_exists: bool


@dataclass(frozen=True, slots=True)
class ReconciliationDecision:
    goal: Goal
    actions: tuple[RecoveryAction, ...]


def branch_publish_key(goal: Goal) -> str:
    return f"goal:{goal.id}:publish-branch"


def pull_request_key(goal: Goal) -> str:
    return f"goal:{goal.id}:ensure-pull-request"


def reconcile(
    goal: Goal,
    observed: ExternalSnapshot,
    completed_effects: frozenset[tuple[str, str]] = frozenset(),
) -> ReconciliationDecision:
    """Reconcile durable local state with authoritative GitHub and runtime facts."""
    try:
        authoritative_state = _LABEL_STATES[observed.lifecycle_label]
    except KeyError as error:
        raise ValueError(f"unsupported lifecycle label: {observed.lifecycle_label}") from error

    actions: list[RecoveryAction] = []
    reconciled = goal
    if authoritative_state is not goal.state:
        reconciled = replace(reconciled, state=authoritative_state)
        actions.append(RecoveryAction.ADOPT_REMOTE_STATE)

    if observed.pull_request_number is not None and (
        reconciled.pull_request_number != observed.pull_request_number
    ):
        reconciled = replace(reconciled, pull_request_number=observed.pull_request_number)
        actions.append(RecoveryAction.ATTACH_PULL_REQUEST)

    publish_effect = ("publish_branch", branch_publish_key(reconciled))
    if observed.branch_exists:
        actions.append(RecoveryAction.REUSE_BRANCH)
    elif publish_effect not in completed_effects:
        actions.extend((RecoveryAction.ENSURE_BRANCH, RecoveryAction.PUBLISH_BRANCH))

    if authoritative_state in {GoalState.WORKING, GoalState.CHANGES_REQUESTED}:
        if not observed.container_exists:
            actions.append(RecoveryAction.RECREATE_CONTAINER)
        actions.append(RecoveryAction.RESUME_GOAL)

    if authoritative_state is GoalState.REVIEW and observed.pull_request_number is None:
        ensure_pr_effect = ("ensure_pull_request", pull_request_key(reconciled))
        if ensure_pr_effect not in completed_effects:
            actions.append(RecoveryAction.ENSURE_PULL_REQUEST)

    if authoritative_state is GoalState.APPROVED:
        actions.append(RecoveryAction.RELEASE_ACTIVE_SLOT)

    return ReconciliationDecision(goal=reconciled, actions=tuple(dict.fromkeys(actions)))

