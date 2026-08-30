from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from agent_orchestrator.domain.models import Blocker


class BlockerKind(StrEnum):
    JUDGMENT = "judgment"
    FORBIDDEN = "forbidden"
    NO_PROGRESS = "no-progress"


@dataclass(frozen=True, slots=True)
class AttemptSignal:
    signature: str
    reason: str
    question: str
    progressed: bool = False
    kind: BlockerKind = BlockerKind.NO_PROGRESS


class BlockingPolicy:
    """Blocks immediate authority gaps and repeated identical no-progress attempts."""

    def __init__(self, repeated_attempt_limit: int = 3) -> None:
        if repeated_attempt_limit < 1:
            raise ValueError("repeated attempt limit must be positive")
        self._limit = repeated_attempt_limit
        self._last_signature: str | None = None
        self._attempts: list[str] = []

    def observe(self, signal: AttemptSignal) -> Blocker | None:
        if signal.kind in {BlockerKind.JUDGMENT, BlockerKind.FORBIDDEN}:
            return Blocker(signal.signature, signal.reason, signal.question, (signal.reason,))
        if signal.progressed:
            self._last_signature = None
            self._attempts.clear()
            return None
        if signal.signature != self._last_signature:
            self._last_signature = signal.signature
            self._attempts = [signal.reason]
        else:
            self._attempts.append(signal.reason)
        if len(self._attempts) < self._limit:
            return None
        return Blocker(
            signal.signature,
            signal.reason,
            signal.question,
            tuple(self._attempts),
        )
