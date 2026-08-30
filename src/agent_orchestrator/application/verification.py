from __future__ import annotations

import asyncio
from dataclasses import dataclass

from agent_orchestrator.application.goal_contract import GoalContract
from agent_orchestrator.application.validation import ValidationReport
from agent_orchestrator.domain.models import (
    Goal,
    RunnerEvent,
    RunnerEventKind,
    RunnerRole,
    VerificationResult,
)
from agent_orchestrator.observability import bound_text
from agent_orchestrator.ports.protocols import Runner


class VerificationProtocolError(RuntimeError):
    """The verifier violated session scope or its structured result contract."""


class VerificationTimedOut(TimeoutError):
    def __init__(self, session_id: str) -> None:
        super().__init__(f"verifier session {session_id} exceeded the supervisor budget")
        self.session_id = session_id


@dataclass(frozen=True, slots=True)
class VerificationRun:
    session_id: str
    result: VerificationResult
    events: tuple[RunnerEvent, ...]


class IndependentVerifier:
    def __init__(self, runner: Runner) -> None:
        self._runner = runner

    async def verify(
        self,
        *,
        goal: Goal,
        contract: GoalContract,
        validation: ValidationReport,
        current_diff: str,
        prior_session_ids: frozenset[str],
        timeout_seconds: float,
    ) -> VerificationRun:
        if timeout_seconds <= 0:
            raise VerificationTimedOut("not-started")
        prompt = self._prompt(contract, validation, current_diff)
        session_id: str | None = None
        events: list[RunnerEvent] = []
        try:
            async with asyncio.timeout(timeout_seconds):
                session_id = await self._runner.start(
                    goal, RunnerRole.VERIFIER, prompt, goal.workspace
                )
                if session_id in prior_session_ids:
                    await self._runner.cancel(session_id)
                    raise VerificationProtocolError("verifier must use a fresh runner session")
                async for event in self._runner.events(session_id):
                    self._assert_event_scope(event, goal, session_id)
                    events.append(event)
        except TimeoutError as error:
            if session_id is not None:
                await self._runner.cancel(session_id)
            raise VerificationTimedOut(session_id or "not-started") from error
        assert session_id is not None
        completion = next(
            (event for event in reversed(events) if event.kind is RunnerEventKind.COMPLETED),
            None,
        )
        if completion is None:
            raise VerificationProtocolError("verifier did not emit a completion result")
        return VerificationRun(
            session_id,
            self._parse_result(contract, completion),
            tuple(events),
        )

    @staticmethod
    def _assert_event_scope(event: RunnerEvent, goal: Goal, session_id: str) -> None:
        if (
            event.goal_id != goal.id
            or event.session_id != session_id
            or event.role is not RunnerRole.VERIFIER
        ):
            raise VerificationProtocolError("verifier emitted an event outside its session")

    @staticmethod
    def _parse_result(contract: GoalContract, completion: RunnerEvent) -> VerificationResult:
        payload = completion.payload
        claimed_pass = payload.get("passed") is True
        raw_evidence = payload.get("criterion_evidence")
        raw_findings = payload.get("findings", ())
        findings: list[str] = []
        if not isinstance(raw_evidence, dict):
            raw_evidence = {}
            findings.append("Verifier did not return a criterion_evidence mapping.")
        elif any(not isinstance(key, str) for key in raw_evidence):
            findings.append("Verifier criterion_evidence keys must be criterion id strings.")
        if not isinstance(raw_findings, (list, tuple)) or not all(
            isinstance(item, str) and item.strip() for item in raw_findings
        ):
            findings.append("Verifier findings must be a list of actionable strings.")
            raw_findings = ()
        else:
            findings.extend(raw_findings)

        evidence: dict[str, tuple[str, ...]] = {}
        expected_ids = {criterion.id for criterion in contract.acceptance_criteria}
        for criterion in contract.acceptance_criteria:
            raw_items = raw_evidence.get(criterion.id)
            if not isinstance(raw_items, (list, tuple)) or not all(
                isinstance(item, str) and item.strip() for item in raw_items
            ):
                findings.append(
                    f"Criterion {criterion.id} lacks concrete supporting evidence."
                )
                evidence[criterion.id] = ()
            else:
                evidence[criterion.id] = tuple(raw_items)
        extra_ids = {key for key in raw_evidence if isinstance(key, str)} - expected_ids
        if extra_ids:
            findings.append(
                f"Verifier returned unknown criteria: {', '.join(sorted(extra_ids))}."
            )
        passed = claimed_pass and not findings and all(evidence.values())
        if not passed and not findings:
            findings.append("Verifier reported failure without an actionable finding.")
        return VerificationResult(passed, evidence, tuple(findings))

    @staticmethod
    def _prompt(
        contract: GoalContract, validation: ValidationReport, current_diff: str
    ) -> str:
        criteria = "\n".join(
            f"- [{criterion.id}] {criterion.description}"
            for criterion in contract.acceptance_criteria
        )
        rules = "\n".join(f"- {rule}" for rule in contract.repository_rules)
        commands = "\n".join(
            f"- {item.command_id}: available={item.available}, exit={item.exit_code}, "
            f"duration={item.duration_seconds:.3f}s\n  output: {item.output}"
            for item in validation.evidence
        )
        bounded_diff = bound_text(current_diff, 64 * 1024)
        return (
            "Independently verify the current result. You are not the implementation lead.\n"
            "Return a completion payload with: passed (boolean), criterion_evidence "
            "(criterion id to non-empty evidence strings), and findings (actionable strings).\n\n"
            f"## Outcome\n{contract.outcome}\n\n"
            f"## Acceptance criteria\n{criteria}\n\n"
            f"## Repository rules\n{rules or '- None supplied.'}\n\n"
            f"## Deterministic evidence\n{commands}\n\n"
            f"## Current diff\n{bounded_diff or '(empty diff)'}\n"
        )
