from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from agent_orchestrator.domain.lifecycle import TransitionAuthority, assert_transition
from agent_orchestrator.domain.models import (
    CommandEvidence,
    Goal,
    GoalState,
    Issue,
    Project,
    RunnerEvent,
    RunnerEventKind,
    RunnerRole,
    utc_now,
)
from agent_orchestrator.ports.protocols import EventStore, Runner, Tracker, Validator, Workspace

LIFECYCLE_LABEL_PREFIX: Final = "agent:"


class SupervisorPolicyError(RuntimeError):
    """An input attempted to cross a supervisor-owned policy boundary."""


class RunnerDidNotComplete(RuntimeError):
    """A runner session ended without a successful completion event."""


@dataclass(frozen=True, slots=True)
class RunOutcome:
    goal: Goal | None
    action: str


class Supervisor:
    """Deterministic coordinator for one in-memory goal at a time.

    Runners can report events, but they never receive the tracker or event-store
    capabilities and therefore cannot authorize lifecycle or GitHub mutations.
    """

    def __init__(
        self,
        *,
        tracker: Tracker,
        runner: Runner,
        workspace: Workspace,
        validator: Validator,
        event_store: EventStore,
    ) -> None:
        self._tracker = tracker
        self._runner = runner
        self._workspace = workspace
        self._validator = validator
        self._event_store = event_store

    async def run_once(self, project: Project) -> RunOutcome:
        active = await self._event_store.active_goal()
        if active is not None:
            if active.project_id != project.id:
                raise SupervisorPolicyError(
                    f"goal {active.id} already owns the single execution slot"
                )
            return await self._resume_or_wait(project, active)

        if not project.eligible:
            return RunOutcome(None, "project-ineligible")

        issue = await self._tracker.find_ready_issue(project)
        if issue is None:
            return RunOutcome(None, "idle")
        self._assert_issue_scope(project, issue)
        self._assert_ready(issue)

        branch, path = await self._workspace.ensure(project, issue.number)
        goal = Goal(
            id=f"{project.id}-{issue.number}",
            project_id=project.id,
            issue_number=issue.number,
            state=GoalState.READY,
            branch=branch,
            workspace=path,
        )
        await self._event_store.save_goal(goal)
        return await self._execute(project, issue, goal, correction=False)

    async def _resume_or_wait(self, project: Project, goal: Goal) -> RunOutcome:
        issue = await self._tracker.get_issue(project, goal.issue_number)
        self._assert_issue_scope(project, issue)

        if "agent:approved" in issue.labels:
            assert_transition(goal.state, GoalState.APPROVED, TransitionAuthority.HUMAN)
            await self._set_state(goal, GoalState.APPROVED)
            return RunOutcome(goal, "approved")

        if "agent:changes-requested" in issue.labels:
            assert_transition(
                goal.state,
                GoalState.CHANGES_REQUESTED,
                TransitionAuthority.HUMAN,
            )
            await self._set_state(goal, GoalState.CHANGES_REQUESTED)
            if not await self._workspace.reconcile(goal):
                raise SupervisorPolicyError("the retained goal workspace cannot be reconciled")
            return await self._execute(project, issue, goal, correction=True)

        return RunOutcome(goal, "waiting-for-human")

    async def _execute(
        self,
        project: Project,
        issue: Issue,
        goal: Goal,
        *,
        correction: bool,
    ) -> RunOutcome:
        assert_transition(goal.state, GoalState.WORKING, TransitionAuthority.SUPERVISOR)
        await self._set_state(goal, GoalState.WORKING)
        await self._tracker.set_operational_label(project, issue.number, "agent:working")

        feedback = "\n".join(issue.comments) if correction else ""
        lead_prompt = self._lead_prompt(issue, feedback)
        await self._run_session(goal, RunnerRole.LEAD, lead_prompt)

        evidence = tuple(await self._validator.validate(project, goal.workspace))
        if not self._evidence_passed(evidence):
            return RunOutcome(goal, "validation-failed")

        verifier_events = await self._run_session(
            goal,
            RunnerRole.VERIFIER,
            self._verifier_prompt(issue, evidence),
        )
        verifier_completion = next(
            event for event in reversed(verifier_events) if event.kind is RunnerEventKind.COMPLETED
        )
        if verifier_completion.payload.get("passed") is not True:
            return RunOutcome(goal, "verification-failed")

        assert_transition(goal.state, GoalState.VERIFIED, TransitionAuthority.SUPERVISOR)
        await self._set_state(goal, GoalState.VERIFIED)

        await self._tracker.publish_branch(goal, f"publish:{goal.id}:{goal.branch}")
        pr_number = await self._tracker.ensure_pull_request(
            goal,
            title=issue.title,
            body=self._review_body(issue, evidence, verifier_completion),
            idempotency_key=f"pr:{goal.id}",
        )
        goal.pull_request_number = pr_number
        assert_transition(goal.state, GoalState.REVIEW, TransitionAuthority.SUPERVISOR)
        await self._set_state(goal, GoalState.REVIEW)
        await self._tracker.set_operational_label(project, issue.number, "agent:review")
        return RunOutcome(goal, "review-ready")

    async def _run_session(
        self,
        goal: Goal,
        role: RunnerRole,
        prompt: str,
    ) -> tuple[RunnerEvent, ...]:
        goal.active_runner_role = role
        await self._event_store.save_goal(goal)
        session_id = await self._runner.start(goal, role, prompt, goal.workspace)
        observed: list[RunnerEvent] = []
        async for event in self._runner.events(session_id):
            if event.goal_id != goal.id or event.session_id != session_id or event.role is not role:
                raise SupervisorPolicyError("runner emitted an event outside its active session")
            observed.append(event)
            await self._event_store.append(event)
        goal.active_runner_role = None
        await self._event_store.save_goal(goal)
        if not observed or observed[-1].kind is not RunnerEventKind.COMPLETED:
            raise RunnerDidNotComplete(f"{role} session {session_id} did not complete")
        return tuple(observed)

    async def _set_state(self, goal: Goal, target: GoalState) -> None:
        goal.state = target
        goal.updated_at = utc_now()
        await self._event_store.save_goal(goal)

    @staticmethod
    def _assert_issue_scope(project: Project, issue: Issue) -> None:
        if issue.repository.casefold() != project.github_identity.casefold():
            raise SupervisorPolicyError(
                f"issue repository {issue.repository!r} is outside {project.github_identity!r}"
            )

    @staticmethod
    def _assert_ready(issue: Issue) -> None:
        lifecycle_labels = {
            label for label in issue.labels if label.startswith(LIFECYCLE_LABEL_PREFIX)
        }
        if lifecycle_labels != {"agent:ready"}:
            raise SupervisorPolicyError("issue is not exclusively authorized with agent:ready")

    @staticmethod
    def _evidence_passed(evidence: Sequence[CommandEvidence]) -> bool:
        return bool(evidence) and all(item.available and item.exit_code == 0 for item in evidence)

    @staticmethod
    def _lead_prompt(issue: Issue, feedback: str) -> str:
        correction = f"\nHuman correction feedback:\n{feedback}" if feedback else ""
        return f"Goal: {issue.title}\n{issue.body}{correction}"

    @staticmethod
    def _verifier_prompt(issue: Issue, evidence: Sequence[CommandEvidence]) -> str:
        checks = ", ".join(item.command_id for item in evidence)
        return f"Independently verify issue #{issue.number}. Deterministic evidence: {checks}"

    @staticmethod
    def _review_body(
        issue: Issue,
        evidence: Sequence[CommandEvidence],
        completion: RunnerEvent,
    ) -> str:
        checks = "\n".join(f"- {item.command_id}: exit={item.exit_code}" for item in evidence)
        return (
            f"## Goal\n{issue.title}\n\n"
            f"## Deterministic checks\n{checks}\n\n"
            f"## Independent verification\n{completion.payload.get('summary', 'passed')}"
        )
