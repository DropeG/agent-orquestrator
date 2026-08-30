from collections.abc import Mapping
from pathlib import Path

import pytest

from agent_orchestrator.adapters.discovery import GitProbe, RepositoryDiscovery
from agent_orchestrator.application.onboarding import (
    OnboardingError,
    OnboardingService,
    OnboardingStatus,
)
from agent_orchestrator.config.models import WorkflowCommand, WorkflowConfig
from agent_orchestrator.domain.models import CommandEvidence


class FakeGit(GitProbe):
    def __init__(self, root: Path) -> None:
        self.root = root

    def run(self, repository: Path, *arguments: str) -> str:
        del repository
        values = {
            ("rev-parse", "--show-toplevel"): str(self.root),
            ("remote", "get-url", "origin"): "https://github.com/DropeG/zipp.git",
            (
                "symbolic-ref",
                "--quiet",
                "--short",
                "refs/remotes/origin/HEAD",
            ): "origin/main",
        }
        return values[arguments]


class FakeSandbox:
    def __init__(self, *, supported: bool = True, fail_id: str | None = None) -> None:
        self.supported = supported
        self.fail_id = fail_id
        self.commands: list[str] = []

    async def supports(self, workflow: WorkflowConfig) -> bool:
        del workflow
        return self.supported

    async def run(self, repository: Path, command: WorkflowCommand) -> CommandEvidence:
        del repository
        self.commands.append(command.id)
        argv = (
            command.argv
            if command.mode == "argv"
            else (command.interpreter, "-c", command.script)
        )
        exit_code = 1 if command.id == self.fail_id else 0
        return CommandEvidence(command.id, argv, exit_code, 0.01, "bounded fake output")


class FakeTracker:
    def __init__(self) -> None:
        self.published: list[tuple[str, str, Mapping[str, str], str]] = []
        self.approved = False
        self.default_files: dict[str, str] = {}

    async def publish_onboarding_proposal(
        self,
        repository: str,
        branch: str,
        files: Mapping[str, str],
        review_body: str,
    ) -> int:
        self.published.append((repository, branch, files, review_body))
        return 17

    async def pull_request_is_human_approved(self, repository: str, number: int) -> bool:
        assert repository == "DropeG/zipp"
        assert number == 17
        return self.approved

    async def read_default_branch_file(
        self, repository: str, default_branch: str, path: str
    ) -> str | None:
        assert repository == "DropeG/zipp"
        assert default_branch == "main"
        return self.default_files.get(path)


def zipp_fixture(root: Path) -> None:
    for path in (
        "requirements.txt",
        "docs/AUTOMATION_DOCUMENTATION_PROTOCOL.md",
        "automations/stock-sync/tests/test_meli_to_shopify_stock.py",
        "automations/stock-sync/scripts/shopify_webhook_catcher.js",
    ):
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.touch()


@pytest.mark.asyncio
async def test_onboarding_produces_branch_packet_but_project_stays_ineligible(
    tmp_path: Path,
) -> None:
    zipp_fixture(tmp_path)
    sandbox = FakeSandbox()
    tracker = FakeTracker()
    service = OnboardingService(RepositoryDiscovery(FakeGit(tmp_path)), sandbox, tracker)

    pending = service.register(tmp_path, "zipp", "dropeg/ZIPP")
    result = await service.propose(pending)

    assert result.registration.status is OnboardingStatus.AWAITING_REVIEW
    assert not result.registration.project.eligible
    assert result.registration.onboarding_pull_request == 17
    assert sandbox.commands == [
        "create-venv",
        "install-python-dependencies",
        "stock-sync-unit",
        "python-compile",
        "webhook-js-syntax",
        "diff-check",
    ]
    repository, branch, files, body = tracker.published[0]
    assert repository == "DropeG/zipp"
    assert branch == "agent/onboard-zipp"
    assert set(files) == {".agent/workflow.yaml", "AGENTS.md"}
    assert "Human review" in body


def test_registration_rejects_mismatched_github_identity(tmp_path: Path) -> None:
    service = OnboardingService(
        RepositoryDiscovery(FakeGit(tmp_path)), FakeSandbox(), FakeTracker()
    )

    with pytest.raises(OnboardingError, match="not another/repository"):
        service.register(tmp_path, "zipp", "another/repository")


@pytest.mark.asyncio
async def test_onboarding_fails_closed_without_sandbox_or_after_first_failed_command(
    tmp_path: Path,
) -> None:
    zipp_fixture(tmp_path)
    tracker = FakeTracker()
    unsupported = OnboardingService(
        RepositoryDiscovery(FakeGit(tmp_path)), FakeSandbox(supported=False), tracker
    )
    pending = unsupported.register(tmp_path, "zipp", "DropeG/zipp")
    with pytest.raises(OnboardingError, match="host fallback is forbidden"):
        await unsupported.propose(pending)

    sandbox = FakeSandbox(fail_id="stock-sync-unit")
    failing = OnboardingService(RepositoryDiscovery(FakeGit(tmp_path)), sandbox, tracker)
    pending = failing.register(tmp_path, "zipp", "DropeG/zipp")
    with pytest.raises(OnboardingError, match="stock-sync-unit"):
        await failing.propose(pending)
    assert sandbox.commands[-1] == "stock-sync-unit"
    assert tracker.published == []


@pytest.mark.asyncio
async def test_eligibility_requires_approval_contract_on_default_branch_and_revalidation(
    tmp_path: Path,
) -> None:
    zipp_fixture(tmp_path)
    sandbox = FakeSandbox()
    tracker = FakeTracker()
    service = OnboardingService(RepositoryDiscovery(FakeGit(tmp_path)), sandbox, tracker)
    result = await service.propose(service.register(tmp_path, "zipp", "DropeG/zipp"))

    unchanged = await service.refresh_eligibility(result.registration)
    assert unchanged.status is OnboardingStatus.AWAITING_REVIEW

    tracker.approved = True
    tracker.default_files[".agent/workflow.yaml"] = result.proposal.workflow_yaml
    still_waiting = await service.refresh_eligibility(result.registration)
    assert still_waiting.status is OnboardingStatus.AWAITING_REVIEW

    tracker.default_files["AGENTS.md"] = result.proposal.agents_markdown
    eligible = await service.refresh_eligibility(result.registration)
    assert eligible.status is OnboardingStatus.ELIGIBLE
    assert eligible.project.eligible
