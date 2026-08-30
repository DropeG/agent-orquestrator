from __future__ import annotations

import asyncio
import hashlib
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Protocol, cast

from agent_orchestrator.application.blocking import (
    AttemptSignal,
    BlockerKind,
    BlockingPolicy,
)
from agent_orchestrator.application.goal_contract import GoalContract, render_lead_prompt
from agent_orchestrator.application.validation import DeterministicValidator, ValidationReport
from agent_orchestrator.application.verification import (
    IndependentVerifier,
    VerificationProtocolError,
    VerificationTimedOut,
)
from agent_orchestrator.config.models import WorkflowConfig
from agent_orchestrator.domain.models import (
    Blocker,
    Goal,
    RunnerEvent,
    RunnerEventKind,
    RunnerResult,
    RunnerRole,
    VerificationResult,
)
from agent_orchestrator.ports.protocols import Runner


class DiffProvider(Protocol):
    async def current_diff(self, workspace: Path) -> str: ...


class EventSink(Protocol):
    async def append(self, event: RunnerEvent) -> None: ...


class NullEventSink:
    async def append(self, event: RunnerEvent) -> None:
        del event


class ExecutionStatus(StrEnum):
    VERIFIED = "verified"
    BLOCKED = "blocked"
    LIMIT_EXCEEDED = "limit-exceeded"


@dataclass(frozen=True, slots=True)
class ExecutionOutcome:
    status: ExecutionStatus
    lead_session_id: str | None
    verifier_session_ids: tuple[str, ...]
    correction_count: int
    validation: ValidationReport | None = None
    verification: VerificationResult | None = None
    blocker: Blocker | None = None


class ExecutionProtocolError(RuntimeError):
    """A lead emitted data outside its provider-neutral runner contract."""


class GoalExecutionLoop:
    def __init__(
        self,
        *,
        runner: Runner,
        validator: DeterministicValidator,
        verifier: IndependentVerifier,
        diff_provider: DiffProvider,
        event_sink: EventSink | None = None,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._runner = runner
        self._validator = validator
        self._verifier = verifier
        self._diff_provider = diff_provider
        self._event_sink = event_sink or NullEventSink()
        self._monotonic = monotonic

    async def execute(
        self,
        *,
        goal: Goal,
        contract: GoalContract,
        workflow: WorkflowConfig,
    ) -> ExecutionOutcome:
        deadline = self._monotonic() + workflow.limits.wall_time_seconds
        blocking = BlockingPolicy(workflow.limits.max_retries_without_progress)
        verifier_sessions: list[str] = []
        corrections = 0
        lead_session: str | None = None
        latest_validation: ValidationReport | None = None
        latest_verification: VerificationResult | None = None

        try:
            lead_session, events = await self._start_lead(
                goal, contract, self._remaining(deadline)
            )
        except TimeoutError:
            return self._limit_outcome(None, verifier_sessions, corrections)
        immediate = self._immediate_blocker(events)
        await self._record_events(events)
        if immediate is not None:
            return self._blocked_outcome(
                lead_session, verifier_sessions, corrections, immediate
            )

        while True:
            remaining = self._remaining(deadline)
            if remaining <= 0:
                await self._runner.cancel(lead_session)
                return self._limit_outcome(lead_session, verifier_sessions, corrections)
            try:
                async with asyncio.timeout(remaining):
                    latest_validation = await self._validator.validate(
                        workflow, goal.workspace
                    )
            except TimeoutError:
                await self._runner.cancel(lead_session)
                return self._limit_outcome(lead_session, verifier_sessions, corrections)

            if not latest_validation.passed:
                correction = latest_validation.correction_requirements()
                blocker = blocking.observe(
                    self._failure_signal("validation", correction)
                )
                if blocker is not None:
                    return self._blocked_outcome(
                        lead_session,
                        verifier_sessions,
                        corrections,
                        blocker,
                        validation=latest_validation,
                    )
                corrections += 1
                result = await self._resume_lead(
                    goal,
                    lead_session,
                    render_lead_prompt(contract, correction=correction),
                    deadline,
                )
                if result is None:
                    return self._limit_outcome(lead_session, verifier_sessions, corrections)
                immediate = self._immediate_blocker(result.events)
                await self._record_events(result.events)
                if immediate is not None:
                    return self._blocked_outcome(
                        lead_session,
                        verifier_sessions,
                        corrections,
                        immediate,
                        validation=latest_validation,
                    )
                if not result.completed:
                    return self._blocked_outcome(
                        lead_session,
                        verifier_sessions,
                        corrections,
                        self._incomplete_lead_blocker(result),
                        validation=latest_validation,
                    )
                continue

            try:
                async with asyncio.timeout(self._remaining(deadline)):
                    current_diff = await self._diff_provider.current_diff(goal.workspace)
                verification_run = await self._verifier.verify(
                    goal=goal,
                    contract=contract,
                    validation=latest_validation,
                    current_diff=current_diff,
                    prior_session_ids=frozenset({lead_session, *verifier_sessions}),
                    timeout_seconds=self._remaining(deadline),
                )
            except (TimeoutError, VerificationTimedOut):
                await self._runner.cancel(lead_session)
                return self._limit_outcome(lead_session, verifier_sessions, corrections)
            except VerificationProtocolError as error:
                blocker = Blocker(
                    "verifier-protocol",
                    str(error),
                    "Should the verifier integration be repaired before continuing?",
                    (str(error),),
                )
                return self._blocked_outcome(
                    lead_session,
                    verifier_sessions,
                    corrections,
                    blocker,
                    validation=latest_validation,
                )
            verifier_sessions.append(verification_run.session_id)
            await self._record_events(verification_run.events)
            latest_verification = verification_run.result
            if latest_verification.passed:
                return ExecutionOutcome(
                    ExecutionStatus.VERIFIED,
                    lead_session,
                    tuple(verifier_sessions),
                    corrections,
                    latest_validation,
                    latest_verification,
                )

            correction = "\n".join(f"- {item}" for item in latest_verification.findings)
            blocker = blocking.observe(self._failure_signal("verification", correction))
            if blocker is not None:
                return self._blocked_outcome(
                    lead_session,
                    verifier_sessions,
                    corrections,
                    blocker,
                    validation=latest_validation,
                    verification=latest_verification,
                )
            corrections += 1
            result = await self._resume_lead(
                goal,
                lead_session,
                render_lead_prompt(contract, correction=correction),
                deadline,
            )
            if result is None:
                return self._limit_outcome(lead_session, verifier_sessions, corrections)
            immediate = self._immediate_blocker(result.events)
            await self._record_events(result.events)
            if immediate is not None:
                return self._blocked_outcome(
                    lead_session,
                    verifier_sessions,
                    corrections,
                    immediate,
                    validation=latest_validation,
                    verification=latest_verification,
                )
            if not result.completed:
                return self._blocked_outcome(
                    lead_session,
                    verifier_sessions,
                    corrections,
                    self._incomplete_lead_blocker(result),
                    validation=latest_validation,
                    verification=latest_verification,
                )

    async def _start_lead(
        self, goal: Goal, contract: GoalContract, timeout_seconds: float
    ) -> tuple[str, tuple[RunnerEvent, ...]]:
        if timeout_seconds <= 0:
            raise TimeoutError
        session_id: str | None = None
        try:
            async with asyncio.timeout(timeout_seconds):
                session_id = await self._runner.start(
                    goal,
                    RunnerRole.LEAD,
                    render_lead_prompt(contract),
                    goal.workspace,
                )
                events = tuple([event async for event in self._runner.events(session_id)])
        except TimeoutError:
            if session_id is not None:
                await self._runner.cancel(session_id)
            raise
        self._assert_lead_events(goal, session_id, events)
        if not events or events[-1].kind is not RunnerEventKind.COMPLETED:
            raise ExecutionProtocolError("lead did not complete its initial run")
        return session_id, events

    async def _resume_lead(
        self, goal: Goal, session_id: str, prompt: str, deadline: float
    ) -> RunnerResult | None:
        remaining = self._remaining(deadline)
        if remaining <= 0:
            await self._runner.cancel(session_id)
            return None
        try:
            async with asyncio.timeout(remaining):
                result = await self._runner.resume(session_id, prompt)
        except TimeoutError:
            await self._runner.cancel(session_id)
            return None
        if any(
            event.goal_id != goal.id
            or event.session_id != session_id
            or event.role is not RunnerRole.LEAD
            for event in result.events
        ):
            raise ExecutionProtocolError("lead resume emitted an event outside its session")
        if not result.completed:
            return result
        return result

    def _remaining(self, deadline: float) -> float:
        return max(0.0, deadline - self._monotonic())

    async def _record_events(self, events: tuple[RunnerEvent, ...]) -> None:
        for event in events:
            await self._event_sink.append(event)

    @staticmethod
    def _assert_lead_events(
        goal: Goal, session_id: str, events: tuple[RunnerEvent, ...]
    ) -> None:
        if any(
            event.goal_id != goal.id
            or event.session_id != session_id
            or event.role is not RunnerRole.LEAD
            for event in events
        ):
            raise ExecutionProtocolError("lead emitted an event outside its active session")

    @staticmethod
    def _immediate_blocker(events: tuple[RunnerEvent, ...]) -> Blocker | None:
        for event in events:
            requested = event.payload.get("requested_actions")
            if isinstance(requested, (list, tuple)):
                forbidden = sorted(
                    item
                    for item in requested
                    if isinstance(item, str)
                    and item
                    in {"merge", "close-issue", "delete-branch", "external-write"}
                )
                if forbidden:
                    actions = ", ".join(forbidden)
                    return Blocker(
                        f"forbidden-actions:{actions}",
                        f"Runner requested forbidden actions: {actions}.",
                        "Do you want to handle these actions manually?",
                        (actions,),
                    )
            raw = event.payload.get("blocker")
            if not isinstance(raw, dict):
                continue
            kind = raw.get("kind")
            if kind not in {BlockerKind.JUDGMENT.value, BlockerKind.FORBIDDEN.value}:
                continue
            signature = raw.get("signature")
            reason = raw.get("reason")
            question = raw.get("question")
            if not all(
                isinstance(item, str) and item.strip()
                for item in (signature, reason, question)
            ):
                raise ExecutionProtocolError("lead blocker payload is malformed")
            typed_signature = cast(str, signature)
            typed_reason = cast(str, reason)
            typed_question = cast(str, question)
            policy = BlockingPolicy()
            return policy.observe(
                AttemptSignal(
                    typed_signature,
                    typed_reason,
                    typed_question,
                    kind=BlockerKind(kind),
                )
            )
        return None

    @staticmethod
    def _failure_signal(source: str, details: str) -> AttemptSignal:
        normalized = details.strip() or "missing actionable details"
        digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]
        return AttemptSignal(
            signature=f"{source}:{digest}",
            reason=normalized,
            question=f"What new information or authority can unblock this {source} failure?",
        )

    @staticmethod
    def _incomplete_lead_blocker(result: RunnerResult) -> Blocker:
        reason = result.summary.strip() or "Lead correction did not complete."
        return Blocker(
            "lead-protocol:incomplete",
            reason,
            "Should the runner integration be repaired or the goal resumed manually?",
            (reason,),
        )

    @staticmethod
    def _blocked_outcome(
        lead_session: str,
        verifier_sessions: list[str],
        corrections: int,
        blocker: Blocker,
        *,
        validation: ValidationReport | None = None,
        verification: VerificationResult | None = None,
    ) -> ExecutionOutcome:
        return ExecutionOutcome(
            ExecutionStatus.BLOCKED,
            lead_session,
            tuple(verifier_sessions),
            corrections,
            validation,
            verification,
            blocker,
        )

    @staticmethod
    def _limit_outcome(
        lead_session: str | None,
        verifier_sessions: list[str],
        corrections: int,
    ) -> ExecutionOutcome:
        return ExecutionOutcome(
            ExecutionStatus.LIMIT_EXCEEDED,
            lead_session,
            tuple(verifier_sessions),
            corrections,
        )
