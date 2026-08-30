from pathlib import Path

import httpx
import pytest
import respx

from agent_orchestrator.adapters.github import GitHubPolicyError, GitHubTracker
from agent_orchestrator.application.intake import OutcomeIssueDraft, WorkCategory
from agent_orchestrator.domain.models import Goal, GoalState, Project


@pytest.fixture
def project() -> Project:
    return Project("demo", Path("/tmp/demo"), "owner", "repo", "main", eligible=True)


@pytest.fixture
def tracker(project: Project) -> GitHubTracker:
    return GitHubTracker(token="test-token", registered_projects={project.id: project})


def issue_draft() -> OutcomeIssueDraft:
    return OutcomeIssueDraft(
        title="Fix checkout",
        category=WorkCategory.FRONTEND,
        goal="Checkout is usable on mobile.",
        problem_evidence=("Button overflows.",),
        observable_result=("Button remains visible.",),
        context_and_importance="Mobile customers need to pay.",
        acceptance_criteria=("Button is visible at 320px.",),
        constraints=("Keep keyboard behavior.",),
        non_goals=("No redesign.",),
        references=("src/checkout.tsx",),
        delivery_evidence=("Comparable screenshots.",),
    )


@respx.mock
async def test_reads_issue_context(project: Project, tracker: GitHubTracker) -> None:
    respx.get("https://api.github.com/repos/owner/repo/issues/12").mock(
        return_value=httpx.Response(
            200,
            json={
                "number": 12,
                "title": "Goal",
                "body": "Outcome",
                "labels": [{"name": "agent:ready"}],
            },
        )
    )
    respx.get("https://api.github.com/repos/owner/repo/issues/12/comments").mock(
        return_value=httpx.Response(200, json=[{"body": "context"}])
    )

    issue = await tracker.get_issue(project, 12)

    assert issue.labels == {"agent:ready"}
    assert issue.comments == ("context",)


@respx.mock
async def test_creates_draft_without_ready_or_execution_mutation(
    project: Project, tracker: GitHubTracker
) -> None:
    creation = respx.post("https://api.github.com/repos/owner/repo/issues").mock(
        return_value=httpx.Response(201, json={"number": 18})
    )

    number = await tracker.upsert_draft_issue(project, issue_draft())

    assert number == 18
    payload = creation.calls[0].request.content.decode()
    assert '"agent:draft"' in payload
    assert "agent:ready" not in payload


@respx.mock
async def test_refuses_to_rewrite_human_authorized_issue_as_draft(
    project: Project, tracker: GitHubTracker
) -> None:
    respx.get("https://api.github.com/repos/owner/repo/issues/18").mock(
        return_value=httpx.Response(
            200,
            json={
                "number": 18,
                "title": "Authorized",
                "body": "Do it",
                "labels": [{"name": "agent:ready"}],
            },
        )
    )
    respx.get("https://api.github.com/repos/owner/repo/issues/18/comments").mock(
        return_value=httpx.Response(200, json=[])
    )

    with pytest.raises(GitHubPolicyError, match="cannot be rewritten"):
        await tracker.upsert_draft_issue(project, issue_draft(), issue_number=18)


@respx.mock
async def test_milestone_comment_is_idempotent(
    project: Project, tracker: GitHubTracker
) -> None:
    route = respx.get("https://api.github.com/repos/owner/repo/issues/12/comments").mock(
        return_value=httpx.Response(
            200, json=[{"body": "Already sent\n<!-- agent-orchestrator:claimed-12 -->"}]
        )
    )
    post = respx.post("https://api.github.com/repos/owner/repo/issues/12/comments")

    await tracker.post_milestone(project, 12, "Working", "claimed-12")

    assert route.called
    assert not post.called


@pytest.mark.parametrize(
    "label", ["agent:ready", "agent:changes-requested", "agent:approved", "bug"]
)
async def test_denies_human_and_arbitrary_labels(
    project: Project, tracker: GitHubTracker, label: str
) -> None:
    with pytest.raises(GitHubPolicyError):
        await tracker.set_operational_label(project, 12, label)


async def test_denies_unrelated_repository(project: Project, tracker: GitHubTracker) -> None:
    unrelated = Project("other", Path("/tmp/other"), "other", "repo", "main")

    with pytest.raises(GitHubPolicyError):
        await tracker.get_issue(unrelated, 1)


async def test_denies_mismatched_branch(project: Project, tracker: GitHubTracker) -> None:
    goal = Goal("demo-12", "demo", 12, GoalState.WORKING, "feature/wrong", Path("/tmp"))

    with pytest.raises(GitHubPolicyError):
        await tracker.publish_branch(goal, "publish-12")


@respx.mock
async def test_branch_publication_is_idempotent(project: Project) -> None:
    published: list[Goal] = []

    async def publish(goal: Goal) -> None:
        published.append(goal)

    tracker = GitHubTracker(
        token="test-token",
        registered_projects={project.id: project},
        branch_publisher=publish,
    )
    respx.get("https://api.github.com/repos/owner/repo/branches/agent/demo/issue-12").mock(
        return_value=httpx.Response(200, json={"name": "agent/demo/issue-12"})
    )
    goal = Goal(
        "demo-12",
        "demo",
        12,
        GoalState.WORKING,
        "agent/demo/issue-12",
        Path("/tmp/demo-12"),
    )

    await tracker.publish_branch(goal, "publish-12")

    assert published == []


@pytest.mark.parametrize("operation", ["merge", "close_issue", "delete_branch"])
async def test_denies_forbidden_operations(tracker: GitHubTracker, operation: str) -> None:
    with pytest.raises(GitHubPolicyError):
        await tracker.forbidden_operation(operation)


@respx.mock
async def test_repeated_pr_creation_updates_existing_pr(
    project: Project, tracker: GitHubTracker
) -> None:
    respx.get("https://api.github.com/repos/owner/repo/pulls").mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "number": 31,
                    "state": "open",
                    "head": {"ref": "agent/demo/issue-12"},
                    "body": "old",
                    "html_url": "https://github.com/owner/repo/pull/31",
                }
            ],
        )
    )
    update = respx.patch("https://api.github.com/repos/owner/repo/pulls/31").mock(
        return_value=httpx.Response(200, json={"number": 31})
    )
    goal = Goal(
        "demo-12",
        "demo",
        12,
        GoalState.VERIFIED,
        "agent/demo/issue-12",
        Path("/tmp/demo-12"),
    )

    number = await tracker.ensure_pull_request(goal, "Title", "Packet", "pr-12")

    assert number == 31
    assert update.called
