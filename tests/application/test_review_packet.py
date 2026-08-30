from pathlib import Path

import pytest

from agent_orchestrator.application.review_packet import (
    ChangeCategory,
    ReviewPacketError,
    build_review_packet,
    render_review_packet,
    required_artifacts,
)
from agent_orchestrator.domain.models import (
    Artifact,
    CommandEvidence,
    VerificationResult,
)


def command() -> CommandEvidence:
    return CommandEvidence("tests", ("pytest", "-q"), 0, 1.25, "2 passed")


def verification() -> VerificationResult:
    return VerificationResult(True, {"AC1": ("pytest passed",)})


def test_frontend_static_change_requires_comparable_screenshots() -> None:
    with pytest.raises(ReviewPacketError, match="screenshot-after"):
        build_review_packet(
            goal="Fix the card layout",
            category=ChangeCategory.FRONTEND,
            scope=("Product card",),
            changed_areas=("src/card.tsx",),
            verification=verification(),
            commands=(command(),),
            artifacts=(Artifact("screenshot-before", Path("before.png"), "Baseline"),),
            limitations=(),
            human_steps=("Open the card.",),
            estimated_review_minutes=2,
        )


def test_motion_adds_video_and_steps_without_replacing_screenshots() -> None:
    assert required_artifacts(
        ChangeCategory.FRONTEND, interaction_requires_motion=True
    ) == {
        "screenshot-before",
        "screenshot-after",
        "short-video",
        "interaction-steps",
    }


def test_review_packet_renders_trace_and_exact_commands() -> None:
    packet = build_review_packet(
        goal="Return a healthy response",
        category=ChangeCategory.BACKEND,
        scope=("Health endpoint",),
        changed_areas=("src/health.py",),
        verification=verification(),
        commands=(command(),),
        artifacts=(
            Artifact("request-or-command", Path("request.txt"), "curl request"),
            Artifact("expected-output", Path("response.json"), "200 response"),
            Artifact("test-result", Path("pytest.txt"), "test log"),
        ),
        limitations=("No load test",),
        human_steps=("Run the provided curl command.", "Confirm HTTP 200."),
        estimated_review_minutes=3,
    )

    rendered = render_review_packet(packet)

    assert "**AC1:** pytest passed" in rendered
    assert "`pytest -q` — passed" in rendered
    assert "1. Run the provided curl command." in rendered


def test_packet_rejects_failed_verification() -> None:
    failed = VerificationResult(False, {"AC1": ()}, ("No evidence",))

    with pytest.raises(ReviewPacketError, match="passing independent verification"):
        build_review_packet(
            goal="Anything",
            category=ChangeCategory.DOCUMENTATION,
            scope=("Docs",),
            changed_areas=("README.md",),
            verification=failed,
            commands=(),
            artifacts=(Artifact("rendered-document", Path("README.md"), "Preview"),),
            limitations=(),
            human_steps=("Read it.",),
            estimated_review_minutes=1,
        )


def test_packet_rejects_slow_human_procedure() -> None:
    with pytest.raises(ReviewPacketError, match="five minutes"):
        build_review_packet(
            goal="Anything",
            category=ChangeCategory.DOCUMENTATION,
            scope=("Docs",),
            changed_areas=("README.md",),
            verification=verification(),
            commands=(),
            artifacts=(Artifact("rendered-document", Path("README.md"), "Preview"),),
            limitations=(),
            human_steps=("Read everything.",),
            estimated_review_minutes=10,
        )

