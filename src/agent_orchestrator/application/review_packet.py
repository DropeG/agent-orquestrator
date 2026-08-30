from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from agent_orchestrator.domain.models import (
    Artifact,
    CommandEvidence,
    ReviewPacket,
    VerificationResult,
)


class ChangeCategory(StrEnum):
    BACKEND = "backend"
    AUTOMATION = "automation"
    SKILL = "skill"
    DOCUMENTATION = "documentation"
    FRONTEND = "frontend"


@dataclass(frozen=True, slots=True)
class EvidenceProfile:
    required_artifact_kinds: frozenset[str]
    required_command_evidence: bool
    instructions: tuple[str, ...]


EVIDENCE_PROFILES: dict[ChangeCategory, EvidenceProfile] = {
    ChangeCategory.BACKEND: EvidenceProfile(
        frozenset({"request-or-command", "expected-output", "test-result"}),
        True,
        ("Include a reproducible request or command and the relevant bounded logs.",),
    ),
    ChangeCategory.AUTOMATION: EvidenceProfile(
        frozenset({"representative-input", "dry-run-output", "edge-cases"}),
        True,
        ("Use fixtures or dry-run mode; never prove automation against production.",),
    ),
    ChangeCategory.SKILL: EvidenceProfile(
        frozenset({"representative-input", "evaluation-output", "edge-cases"}),
        True,
        ("Include the exact command needed to repeat the evaluation.",),
    ),
    ChangeCategory.DOCUMENTATION: EvidenceProfile(
        frozenset({"rendered-document"}),
        False,
        ("Link the rendered result and identify changed sections.",),
    ),
    ChangeCategory.FRONTEND: EvidenceProfile(
        frozenset({"screenshot-before", "screenshot-after"}),
        True,
        ("Capture the same route, data, viewport, and state before and after.",),
    ),
}


class ReviewPacketError(ValueError):
    pass


def required_artifacts(
    category: ChangeCategory, *, interaction_requires_motion: bool = False
) -> frozenset[str]:
    required = EVIDENCE_PROFILES[category].required_artifact_kinds
    if category is ChangeCategory.FRONTEND and interaction_requires_motion:
        return required | {"short-video", "interaction-steps"}
    return required


def build_review_packet(
    *,
    goal: str,
    category: ChangeCategory,
    scope: tuple[str, ...],
    changed_areas: tuple[str, ...],
    verification: VerificationResult,
    commands: tuple[CommandEvidence, ...],
    artifacts: tuple[Artifact, ...],
    limitations: tuple[str, ...],
    human_steps: tuple[str, ...],
    estimated_review_minutes: int,
    interaction_requires_motion: bool = False,
) -> ReviewPacket:
    if not verification.passed:
        raise ReviewPacketError("review handoff requires passing independent verification")
    if estimated_review_minutes > 5:
        raise ReviewPacketError("human review procedure must be designed for five minutes or less")
    if not human_steps:
        raise ReviewPacketError("human review procedure cannot be empty")

    profile = EVIDENCE_PROFILES[category]
    if profile.required_command_evidence and not commands:
        raise ReviewPacketError(f"{category.value} review requires executed command evidence")

    present_kinds = {artifact.kind for artifact in artifacts}
    missing = required_artifacts(
        category, interaction_requires_motion=interaction_requires_motion
    ) - present_kinds
    if missing:
        raise ReviewPacketError(f"missing required evidence: {', '.join(sorted(missing))}")

    return ReviewPacket(
        goal=goal,
        scope=scope,
        changed_areas=changed_areas,
        acceptance_trace=verification.criterion_evidence,
        commands=commands,
        artifacts=artifacts,
        limitations=limitations,
        human_steps=human_steps,
    )


def render_review_packet(packet: ReviewPacket) -> str:
    sections = [
        "## Goal",
        packet.goal,
        "## Scope",
        *[f"- {item}" for item in packet.scope],
        "## Changed areas",
        *[f"- `{item}`" for item in packet.changed_areas],
        "## Acceptance evidence",
    ]
    for criterion, evidence in packet.acceptance_trace.items():
        sections.append(f"- **{criterion}:** {'; '.join(evidence)}")

    sections.extend(["## Commands"])
    for command in packet.commands:
        status = "passed" if command.available and command.exit_code == 0 else "not passed"
        sections.append(
            f"- `{_render_argv(command.command)}` — {status} "
            f"({command.duration_seconds:.2f}s, exit {command.exit_code})"
        )

    sections.extend(["## Evidence"])
    sections.extend(
        f"- [{artifact.kind}]({artifact.path.as_posix()}): {artifact.description}"
        for artifact in packet.artifacts
    )
    sections.extend(["## Known limitations"])
    sections.extend(f"- {item}" for item in packet.limitations or ("None recorded.",))
    sections.extend(["## Human review (under five minutes)"])
    sections.extend(f"{index}. {step}" for index, step in enumerate(packet.human_steps, start=1))
    return "\n\n".join(sections) + "\n"


def _render_argv(argv: tuple[str, ...]) -> str:
    return " ".join(argv)

