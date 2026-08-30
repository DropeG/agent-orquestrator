from __future__ import annotations

from collections import deque
from pathlib import Path

import pytest

from agent_orchestrator.application.blocking import (
    AttemptSignal,
    BlockerKind,
    BlockingPolicy,
)
from agent_orchestrator.application.execution_loop import (
    ExecutionStatus,
    GoalExecutionLoop,
)
from agent_orchestrator.application.goal_contract import (
    GoalContract,
    build_goal_contract,
    render_lead_prompt,
)
from agent_orchestrator.application.validation import (
    CommandUnavailable,
    DeterministicValidator,
    RawCommandResult,
)
from agent_orchestrator.application.verification import (
    IndependentVerifier,
    VerificationProtocolError,
)
from agent_orchestrator.config import WorkflowConfig, loads_workflow
from agent_orchestrator.config.models import WorkflowCommand
from agent_orchestrator.domain.models import (
    AcceptanceCriterion,
    Goal,
    GoalState,
    Issue,
    Project,
    RunnerEvent,
    RunnerEventKind,
    RunnerResult,
    RunnerRole,
)


def workflow() -> WorkflowConfig:
    return loads_workflow(
        """
version: 1
project: {id: zipp, repository: DropeG/zipp, default_branch: main}
setup: {commands: []}
checks:
  required:
    - {id: unit, mode: argv, argv: [python, -m, unittest]}
  unavailable: [lint]
review: {profile: automation, instructions: [Review evidence.]}
sandbox:
  engine: colima
  image: local/test:1
  mount: issue-worktree-only
  network_default: deny
  resources: {cpus: 2, memory_mb: 2048, disk_mb: 4096}
limits:
  wall_time_seconds: 60
  max_output_bytes_per_command: 1024
  max_retries_without_progress: 3
permissions:
  writable_paths: [src/**]
  denied_read_paths: [.env]
  denied_write_paths: [.git, .git/**, .env]
  denied_command_tokens: [--apply, --publish]
  external_writes: deny
  github_credentials: supervisor-only
evidence:
  required: [acceptance-trace, changed-files, command-results, limitations, human-review-steps]
  profiles: {automation: {logs: true}}
"""
    )


def project() -> Project:
    return Project("zipp", Path("/repo/zipp"), "DropeG", "zipp", "main", eligible=True)


def issue() -> Issue:
    return Issue(
        "DropeG/zipp",
        42,
        "Keep checkout responsive",
        "Users observe a frozen checkout.",
        frozenset({"agent:ready"}),
        (
            AcceptanceCriterion("responsive", "Checkout remains responsive."),
            AcceptanceCriterion("regression", "Existing behavior remains covered."),
        ),
    )


def goal() -> Goal:
    return Goal(
        "zipp-42",
        "zipp",
        42,
        GoalState.WORKING,
        "agent/zipp/issue-42",
        Path("/worktrees/zipp-42"),
    )


def contract() -> GoalContract:
    return build_goal_contract(
        project=project(),
        issue=issue(),
        workflow=workflow(),
        repository_rules=("Preserve public behavior.",),
    )


class FakeExecutor:
    def __init__(self, results: list[RawCommandResult | Exception]) -> None:
        self.results = deque(results)
        self.calls: list[str] = []

    async def execute(
        self, workspace: Path, command: WorkflowCommand
    ) -> RawCommandResult:
        del workspace
        self.calls.append(command.id)
        result = self.results.popleft()
        if isinstance(result, Exception):
            raise result
        return result


class FakeRunner:
    def __init__(self, verifier_payloads: list[dict[str, object]] | None = None) -> None:
        self.verifier_payloads = deque(verifier_payloads or [])
        self.events_by_session: dict[str, tuple[RunnerEvent, ...]] = {}
        self.starts: list[tuple[str, RunnerRole, str]] = []
        self.resumes: list[tuple[str, str]] = []
        self.cancelled: list[str] = []
        self.lead_payload: dict[str, object] = {"summary": "implemented"}
        self.duplicate_verifier_session = False

    async def start(
        self, selected_goal: Goal, role: RunnerRole, prompt: str, workspace: Path
    ) -> str:
        del workspace
        if role is RunnerRole.LEAD:
            session = "lead-1"
            payload = self.lead_payload
        else:
            session = (
                "lead-1"
                if self.duplicate_verifier_session
                else f"verifier-{sum(item[1] is RunnerRole.VERIFIER for item in self.starts) + 1}"
            )
            payload = self.verifier_payloads.popleft()
        self.starts.append((session, role, prompt))
        self.events_by_session[session] = (
            RunnerEvent(
                selected_goal.id,
                session,
                role,
                RunnerEventKind.COMPLETED,
                payload,
            ),
        )
        return session

    async def events(self, session_id: str):  # type: ignore[no-untyped-def]
        for event in self.events_by_session[session_id]:
            yield event

    async def resume(self, session_id: str, prompt: str) -> RunnerResult:
        self.resumes.append((session_id, prompt))
        event = RunnerEvent(
            "zipp-42",
            session_id,
            RunnerRole.LEAD,
            RunnerEventKind.COMPLETED,
            {"summary": "corrected"},
        )
        return RunnerResult(session_id, True, "corrected", (event,))

    async def cancel(self, session_id: str) -> None:
        self.cancelled.append(session_id)


class FakeDiff:
    async def current_diff(self, workspace: Path) -> str:
        del workspace
        return "diff --git a/file b/file\n+fixed"


class FakeEventSink:
    def __init__(self) -> None:
        self.events: list[RunnerEvent] = []

    async def append(self, event: RunnerEvent) -> None:
        self.events.append(event)


def passing_verification() -> dict[str, object]:
    return {
        "passed": True,
        "criterion_evidence": {
            "responsive": ["unit command passed", "diff updates timeout"],
            "regression": ["existing unittest suite passed"],
        },
        "findings": [],
    }


def test_goal_contract_is_outcome_level_and_does_not_prescribe_a_plan() -> None:
    built = contract()
    prompt = render_lead_prompt(built)

    assert built.outcome == "Keep checkout responsive"
    assert "Choose your own investigation and implementation path" in prompt
    assert "responsive" in prompt
    assert "--apply" in prompt
    assert not hasattr(built, "implementation_plan")


async def test_validation_records_exact_results_bounded_redacted_output_and_gaps() -> None:
    secret = "github_pat_" + "A" * 30
    executor = FakeExecutor([RawCommandResult(0, secret + "x" * 4000, "warning")])
    report = await DeterministicValidator(executor).validate(
        workflow(), Path("/worktrees/zipp-42")
    )

    assert report.passed
    assert report.required[0].command == ("python", "-m", "unittest")
    assert report.required[0].exit_code == 0
    assert report.required[0].duration_seconds >= 0
    assert secret not in report.required[0].output
    assert len(report.required[0].output.encode()) <= 1024
    assert report.gaps[0].command_id == "unavailable-lint"
    assert not report.gaps[0].available


async def test_validation_records_required_command_as_unavailable_without_passing() -> None:
    executor = FakeExecutor([CommandUnavailable("python is absent from image")])

    report = await DeterministicValidator(executor).validate(
        workflow(), Path("/worktrees/zipp-42")
    )

    assert not report.passed
    assert report.required[0].exit_code is None
    assert not report.required[0].available
    assert "python is absent" in report.correction_requirements()


async def test_verifier_requires_fresh_session_and_evidence_for_every_criterion() -> None:
    runner = FakeRunner(
        [
            {
                "passed": True,
                "criterion_evidence": {"responsive": ["test passed"]},
                "findings": [],
            }
        ]
    )
    validation = await DeterministicValidator(
        FakeExecutor([RawCommandResult(0, "ok")])
    ).validate(workflow(), Path("/worktrees/zipp-42"))
    run = await IndependentVerifier(runner).verify(
        goal=goal(),
        contract=contract(),
        validation=validation,
        current_diff="diff",
        prior_session_ids=frozenset({"lead-1"}),
        timeout_seconds=2,
    )

    assert not run.result.passed
    assert any("regression" in finding for finding in run.result.findings)

    duplicate = FakeRunner([passing_verification()])
    duplicate.duplicate_verifier_session = True
    with pytest.raises(VerificationProtocolError, match="fresh"):
        await IndependentVerifier(duplicate).verify(
            goal=goal(),
            contract=contract(),
            validation=validation,
            current_diff="diff",
            prior_session_ids=frozenset({"lead-1"}),
            timeout_seconds=2,
        )
    assert duplicate.cancelled == ["lead-1"]


async def test_failed_verification_returns_to_same_lead_and_repeats_all_gates() -> None:
    runner = FakeRunner(
        [
            {
                "passed": False,
                "criterion_evidence": {
                    "responsive": ["unit passed"],
                    "regression": ["inspection"],
                },
                "findings": ["Add a regression assertion."],
            },
            passing_verification(),
        ]
    )
    executor = FakeExecutor([RawCommandResult(0, "ok"), RawCommandResult(0, "ok")])
    event_sink = FakeEventSink()
    loop = GoalExecutionLoop(
        runner=runner,
        validator=DeterministicValidator(executor),
        verifier=IndependentVerifier(runner),
        diff_provider=FakeDiff(),
        event_sink=event_sink,
    )

    outcome = await loop.execute(goal=goal(), contract=contract(), workflow=workflow())

    assert outcome.status is ExecutionStatus.VERIFIED
    assert outcome.correction_count == 1
    assert executor.calls == ["unit", "unit"]
    assert [item[0] for item in runner.resumes] == ["lead-1"]
    assert "Add a regression assertion" in runner.resumes[0][1]
    assert outcome.verifier_session_ids == ("verifier-1", "verifier-2")
    assert [event.role for event in event_sink.events] == [
        RunnerRole.LEAD,
        RunnerRole.VERIFIER,
        RunnerRole.LEAD,
        RunnerRole.VERIFIER,
    ]


async def test_three_identical_validation_failures_block_without_endless_retry() -> None:
    runner = FakeRunner()
    executor = FakeExecutor([RawCommandResult(1, "same failure") for _ in range(3)])
    loop = GoalExecutionLoop(
        runner=runner,
        validator=DeterministicValidator(executor),
        verifier=IndependentVerifier(runner),
        diff_provider=FakeDiff(),
    )

    outcome = await loop.execute(goal=goal(), contract=contract(), workflow=workflow())

    assert outcome.status is ExecutionStatus.BLOCKED
    assert outcome.blocker is not None
    assert outcome.blocker.signature.startswith("validation:")
    assert len(outcome.blocker.attempts) == 3
    assert outcome.correction_count == 2
    assert len(runner.resumes) == 2
    assert outcome.verifier_session_ids == ()


@pytest.mark.parametrize("kind", ["judgment", "forbidden"])
async def test_judgment_and_forbidden_actions_block_immediately(kind: str) -> None:
    runner = FakeRunner()
    runner.lead_payload = {
        "blocker": {
            "kind": kind,
            "signature": f"{kind}:approval",
            "reason": "Explicit human authority is required.",
            "question": "Do you authorize this exact action?",
        }
    }
    executor = FakeExecutor([])
    loop = GoalExecutionLoop(
        runner=runner,
        validator=DeterministicValidator(executor),
        verifier=IndependentVerifier(runner),
        diff_provider=FakeDiff(),
    )

    outcome = await loop.execute(goal=goal(), contract=contract(), workflow=workflow())

    assert outcome.status is ExecutionStatus.BLOCKED
    assert outcome.blocker is not None and outcome.blocker.signature.startswith(kind)
    assert executor.calls == []


async def test_requested_forbidden_supervisor_action_blocks_immediately() -> None:
    runner = FakeRunner()
    runner.lead_payload = {"requested_actions": ["merge", "close-issue"]}
    loop = GoalExecutionLoop(
        runner=runner,
        validator=DeterministicValidator(FakeExecutor([])),
        verifier=IndependentVerifier(runner),
        diff_provider=FakeDiff(),
    )

    outcome = await loop.execute(goal=goal(), contract=contract(), workflow=workflow())

    assert outcome.status is ExecutionStatus.BLOCKED
    assert outcome.blocker is not None
    assert "merge" in outcome.blocker.reason


async def test_wall_limit_is_owned_by_supervisor_and_cancels_lead() -> None:
    ticks = iter((0.0, 0.0, 61.0))
    runner = FakeRunner()
    loop = GoalExecutionLoop(
        runner=runner,
        validator=DeterministicValidator(FakeExecutor([])),
        verifier=IndependentVerifier(runner),
        diff_provider=FakeDiff(),
        monotonic=lambda: next(ticks),
    )

    outcome = await loop.execute(goal=goal(), contract=contract(), workflow=workflow())

    assert outcome.status is ExecutionStatus.LIMIT_EXCEEDED
    assert runner.cancelled == ["lead-1"]


def test_blocking_policy_resets_after_real_progress() -> None:
    policy = BlockingPolicy(3)
    stalled = AttemptSignal("same", "failed", "help?")
    assert policy.observe(stalled) is None
    assert policy.observe(stalled) is None
    assert policy.observe(AttemptSignal("progress", "changed", "", progressed=True)) is None
    assert policy.observe(stalled) is None
    assert policy.observe(stalled) is None
    assert policy.observe(stalled) is not None


def test_immediate_blocker_policy_does_not_wait_for_three_attempts() -> None:
    blocker = BlockingPolicy().observe(
        AttemptSignal(
            "forbidden:publish",
            "Publishing is not authorized.",
            "Authorize publication?",
            kind=BlockerKind.FORBIDDEN,
        )
    )

    assert blocker is not None
    assert blocker.signature == "forbidden:publish"
