import pytest

from agent_orchestrator.domain.lifecycle import (
    InvalidTransition,
    TransitionAuthority,
    assert_transition,
    can_transition,
)
from agent_orchestrator.domain.models import GoalState


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (GoalState.DRAFT, GoalState.READY),
        (GoalState.REVIEW, GoalState.CHANGES_REQUESTED),
        (GoalState.REVIEW, GoalState.APPROVED),
    ],
)
def test_human_controls_authorization_transitions(
    current: GoalState,
    target: GoalState,
) -> None:
    assert can_transition(current, target, TransitionAuthority.HUMAN)
    assert not can_transition(current, target, TransitionAuthority.SUPERVISOR)
    assert not can_transition(current, target, TransitionAuthority.RUNNER)


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (GoalState.READY, GoalState.WORKING),
        (GoalState.CHANGES_REQUESTED, GoalState.WORKING),
        (GoalState.WORKING, GoalState.BLOCKED),
        (GoalState.WORKING, GoalState.VERIFIED),
        (GoalState.VERIFIED, GoalState.REVIEW),
    ],
)
def test_supervisor_controls_operational_transitions(
    current: GoalState,
    target: GoalState,
) -> None:
    assert can_transition(current, target, TransitionAuthority.SUPERVISOR)
    assert not can_transition(current, target, TransitionAuthority.HUMAN)
    assert not can_transition(current, target, TransitionAuthority.RUNNER)


def test_runner_cannot_transition_lifecycle() -> None:
    for current in GoalState:
        for target in GoalState:
            with pytest.raises(InvalidTransition):
                assert_transition(current, target, TransitionAuthority.RUNNER)
