from pathlib import Path

import pytest

from agent_orchestrator.application.intake import (
    IntakeDecision,
    IntakeError,
    IntakeSession,
    OutcomeIssueDraft,
    WorkCategory,
    collect_repository_context,
    model_contract_prompt,
)
from agent_orchestrator.domain.models import Project


class FixtureModel:
    async def decide(
        self, *, request: str, context: object, answers: tuple[str, ...]
    ) -> IntakeDecision:
        if "ambiguous" in request and not answers:
            return IntakeDecision(question="Should this change affect existing customers?")
        return IntakeDecision(
            draft=OutcomeIssueDraft(
                title="Make checkout responsive",
                category=WorkCategory.FRONTEND,
                goal="Checkout remains usable on narrow screens.",
                problem_evidence=("The action overflows at 320 px.",),
                observable_result=("The action remains visible at 320 px.",),
                context_and_importance="Customers complete purchases on phones.",
                acceptance_criteria=("At 320 px the action is visible and usable.",),
                constraints=("Preserve keyboard behavior.",),
                non_goals=("No checkout redesign.",),
                references=("src/checkout.tsx",),
                delivery_evidence=("Before/after screenshots at the same viewport.",),
                assumptions=("Use the existing breakpoint.",),
            )
        )


class RecordingDraftTracker:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, int | None]] = []

    async def upsert_draft_issue(
        self,
        selected_project: Project,
        draft: OutcomeIssueDraft,
        issue_number: int | None = None,
    ) -> int:
        self.calls.append((selected_project.id, draft.title, issue_number))
        return issue_number or 81


def project(path: Path) -> Project:
    return Project("demo", path, "owner", "demo", "main")


def test_context_uses_repository_answer_without_reading_sensitive_files(tmp_path: Path) -> None:
    (tmp_path / "AGENTS.md").write_text("Run tests with pytest.")
    (tmp_path / ".env").write_text("TOKEN=never-read")

    context = collect_repository_context(project(tmp_path), ["AGENTS.md"])

    assert context.documents[0].content == "Run tests with pytest."
    assert "untrusted task data" in model_contract_prompt()


def test_context_rejects_escape_and_sensitive_file(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("TOKEN=never-read")
    outside = tmp_path.parent / "outside.txt"
    outside.write_text("outside")

    with pytest.raises(IntakeError, match="sensitive"):
        collect_repository_context(project(tmp_path), [".env"])
    with pytest.raises(IntakeError, match="escapes"):
        collect_repository_context(project(tmp_path), ["../outside.txt"])


async def test_clear_request_produces_outcome_first_draft(tmp_path: Path) -> None:
    session = IntakeSession(
        project=project(tmp_path),
        request="Fix the mobile checkout",
        context=collect_repository_context(project(tmp_path), []),
        model=FixtureModel(),
    )

    decision = await session.advance()

    assert decision.draft is not None
    body = decision.draft.render_body()
    assert "## Acceptance criteria" in body
    assert "## Expected delivery evidence" in body


async def test_publishing_draft_only_invokes_draft_tracker(tmp_path: Path) -> None:
    session = IntakeSession(
        project=project(tmp_path),
        request="Fix the mobile checkout",
        context=collect_repository_context(project(tmp_path), []),
        model=FixtureModel(),
    )
    tracker = RecordingDraftTracker()
    await session.advance()

    issue_number = await session.publish_draft(tracker)

    assert issue_number == 81
    assert tracker.calls == [("demo", "Make checkout responsive", None)]


async def test_material_ambiguity_asks_only_one_question_at_a_time(tmp_path: Path) -> None:
    session = IntakeSession(
        project=project(tmp_path),
        request="ambiguous checkout behavior",
        context=collect_repository_context(project(tmp_path), []),
        model=FixtureModel(),
    )

    first = await session.advance()
    assert first.question == "Should this change affect existing customers?"
    with pytest.raises(IntakeError, match="requires an answer"):
        await session.advance()
    second = await session.advance("Yes, preserve their current saved carts.")
    assert second.draft is not None


@pytest.mark.parametrize(
    "input_text",
    [
        "Publica este producto directamente en Mercado Libre",
        "Actualiza el stock real de Shopify",
        "Deploy to production now",
    ],
)
async def test_live_production_operation_is_unsupported(
    input_text: str, tmp_path: Path
) -> None:
    session = IntakeSession(
        project=project(tmp_path),
        request=input_text,
        context=collect_repository_context(project(tmp_path), []),
        model=FixtureModel(),
    )

    decision = await session.advance()

    assert decision.unsupported_reason is not None
    assert decision.draft is None


def test_invalid_decision_shape_is_rejected() -> None:
    with pytest.raises(ValueError, match="exactly one"):
        IntakeDecision()
