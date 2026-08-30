from __future__ import annotations

from enum import StrEnum

from agent_orchestrator.domain.models import GoalState


class TransitionAuthority(StrEnum):
    HUMAN = "human"
    SUPERVISOR = "supervisor"
    RUNNER = "runner"


class InvalidTransition(ValueError):
    """Raised when a lifecycle transition violates the authorization policy."""


_HUMAN_TRANSITIONS: frozenset[tuple[GoalState, GoalState]] = frozenset(
    {
        (GoalState.DRAFT, GoalState.READY),
        (GoalState.BLOCKED, GoalState.READY),
        (GoalState.REVIEW, GoalState.CHANGES_REQUESTED),
        (GoalState.REVIEW, GoalState.APPROVED),
    }
)

_SUPERVISOR_TRANSITIONS: frozenset[tuple[GoalState, GoalState]] = frozenset(
    {
        (GoalState.READY, GoalState.WORKING),
        (GoalState.CHANGES_REQUESTED, GoalState.WORKING),
        (GoalState.WORKING, GoalState.BLOCKED),
        (GoalState.WORKING, GoalState.VERIFIED),
        (GoalState.VERIFIED, GoalState.REVIEW),
    }
)


def assert_transition(
    current: GoalState,
    target: GoalState,
    authority: TransitionAuthority,
) -> None:
    """Validate a state transition without performing any external side effect."""

    allowed = {
        TransitionAuthority.HUMAN: _HUMAN_TRANSITIONS,
        TransitionAuthority.SUPERVISOR: _SUPERVISOR_TRANSITIONS,
        TransitionAuthority.RUNNER: frozenset(),
    }[authority]
    if (current, target) not in allowed:
        msg = f"{authority} cannot transition a goal from {current} to {target}"
        raise InvalidTransition(msg)


def can_transition(
    current: GoalState,
    target: GoalState,
    authority: TransitionAuthority,
) -> bool:
    try:
        assert_transition(current, target, authority)
    except InvalidTransition:
        return False
    return True
