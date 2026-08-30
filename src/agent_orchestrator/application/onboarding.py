from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from agent_orchestrator.adapters.discovery import ContractProposal, RepositoryDiscovery
from agent_orchestrator.config import WorkflowConfig, loads_workflow
from agent_orchestrator.config.models import WorkflowCommand
from agent_orchestrator.domain.models import CommandEvidence, Project


class OnboardingError(RuntimeError):
    """A fail-closed onboarding policy violation."""


class OnboardingStatus(StrEnum):
    PENDING = "pending"
    AWAITING_REVIEW = "awaiting-review"
    ELIGIBLE = "eligible"
    UNSUPPORTED = "unsupported"


@dataclass(frozen=True, slots=True)
class RegisteredProject:
    project: Project
    status: OnboardingStatus
    onboarding_pull_request: int | None = None


@dataclass(frozen=True, slots=True)
class OnboardingReviewPacket:
    repository: str
    branch: str
    files: tuple[str, ...]
    commands: tuple[CommandEvidence, ...]
    limitations: tuple[str, ...]
    human_steps: tuple[str, ...]

    def render(self) -> str:
        command_lines = "\n".join(
            f"- `{evidence.command_id}`: exit={evidence.exit_code}, "
            f"available={str(evidence.available).lower()}"
            for evidence in self.commands
        )
        limitation_lines = "\n".join(f"- {item}" for item in self.limitations)
        human_lines = "\n".join(
            f"{index}. {step}" for index, step in enumerate(self.human_steps, 1)
        )
        return (
            f"## Onboarding contract for {self.repository}\n\n"
            f"Branch: `{self.branch}`\n\n"
            f"### Validated commands\n{command_lines}\n\n"
            f"### Limitations\n{limitation_lines}\n\n"
            f"### Human review\n{human_lines}\n"
        )


@dataclass(frozen=True, slots=True)
class OnboardingResult:
    registration: RegisteredProject
    proposal: ContractProposal
    packet: OnboardingReviewPacket


class OnboardingSandbox(Protocol):
    async def supports(self, workflow: WorkflowConfig) -> bool: ...

    async def run(
        self, repository: Path, command: WorkflowCommand
    ) -> CommandEvidence: ...


class OnboardingTracker(Protocol):
    async def publish_onboarding_proposal(
        self,
        repository: str,
        branch: str,
        files: Mapping[str, str],
        review_body: str,
    ) -> int: ...

    async def pull_request_is_human_approved(self, repository: str, number: int) -> bool: ...

    async def read_default_branch_file(
        self, repository: str, default_branch: str, path: str
    ) -> str | None: ...


class OnboardingService:
    def __init__(
        self,
        discovery: RepositoryDiscovery,
        sandbox: OnboardingSandbox,
        tracker: OnboardingTracker,
    ) -> None:
        self._discovery = discovery
        self._sandbox = sandbox
        self._tracker = tracker

    def register(
        self, selected_path: Path, project_id: str, expected_repository: str
    ) -> RegisteredProject:
        facts = self._discovery.discover(selected_path)
        if facts.github_identity.casefold() != expected_repository.casefold():
            raise OnboardingError(
                f"selected repository is {facts.github_identity}, not {expected_repository}"
            )
        project = Project(
            id=project_id,
            local_path=facts.root,
            github_owner=facts.github_owner,
            github_name=facts.github_name,
            default_branch=facts.default_branch,
            eligible=False,
        )
        return RegisteredProject(project, OnboardingStatus.PENDING)

    async def propose(self, registration: RegisteredProject) -> OnboardingResult:
        if registration.status is not OnboardingStatus.PENDING:
            raise OnboardingError("onboarding proposal requires a pending registration")
        facts = self._discovery.discover(registration.project.local_path)
        self._assert_same_repository(
            registration.project, facts.github_identity, facts.default_branch
        )
        proposal = self._discovery.propose_contract(facts, registration.project.id)
        evidence = await self._validate_commands(registration.project.local_path, proposal.workflow)
        failures = [item for item in evidence if not item.available or item.exit_code != 0]
        if failures:
            failed = ", ".join(item.command_id for item in failures)
            raise OnboardingError(f"required onboarding commands failed closed: {failed}")

        branch = f"agent/onboard-{registration.project.id}"
        files = {
            ".agent/workflow.yaml": proposal.workflow_yaml,
            "AGENTS.md": proposal.agents_markdown,
        }
        packet = OnboardingReviewPacket(
            repository=registration.project.github_identity,
            branch=branch,
            files=tuple(files),
            commands=tuple(evidence),
            limitations=(
                "No repository-wide lint, typecheck, or build gate is currently available.",
                "Live Shopify and Mercado Libre probes are excluded from automatic validation.",
            ),
            human_steps=(
                "Review the generated workflow permissions and repository map.",
                "Confirm the required commands ran in the configured sandbox.",
                "Approve and merge the onboarding pull request manually.",
            ),
        )
        pull_request = await self._tracker.publish_onboarding_proposal(
            registration.project.github_identity, branch, files, packet.render()
        )
        updated = replace(
            registration,
            status=OnboardingStatus.AWAITING_REVIEW,
            onboarding_pull_request=pull_request,
        )
        return OnboardingResult(updated, proposal, packet)

    async def refresh_eligibility(self, registration: RegisteredProject) -> RegisteredProject:
        pull_request = registration.onboarding_pull_request
        if registration.status is not OnboardingStatus.AWAITING_REVIEW or pull_request is None:
            raise OnboardingError("eligibility requires an onboarding pull request awaiting review")
        identity = registration.project.github_identity
        if not await self._tracker.pull_request_is_human_approved(identity, pull_request):
            return registration
        workflow_content = await self._tracker.read_default_branch_file(
            identity, registration.project.default_branch, ".agent/workflow.yaml"
        )
        agents_content = await self._tracker.read_default_branch_file(
            identity, registration.project.default_branch, "AGENTS.md"
        )
        if workflow_content is None or agents_content is None:
            return registration
        workflow = loads_workflow(workflow_content)
        self._assert_contract_identity(registration.project, workflow)
        evidence = await self._validate_commands(registration.project.local_path, workflow)
        if any(not item.available or item.exit_code != 0 for item in evidence):
            return registration
        return replace(
            registration,
            project=replace(registration.project, eligible=True),
            status=OnboardingStatus.ELIGIBLE,
        )

    async def _validate_commands(
        self, repository: Path, workflow: WorkflowConfig
    ) -> Sequence[CommandEvidence]:
        if not await self._sandbox.supports(workflow):
            raise OnboardingError("configured sandbox is unavailable; host fallback is forbidden")
        results: list[CommandEvidence] = []
        for command in (*workflow.setup.commands, *workflow.checks.required):
            evidence = await self._sandbox.run(repository, command)
            results.append(evidence)
            if not evidence.available or evidence.exit_code != 0:
                break
        return results

    @staticmethod
    def _assert_same_repository(project: Project, identity: str, default_branch: str) -> None:
        if project.github_identity.casefold() != identity.casefold():
            raise OnboardingError("repository identity changed after registration")
        if project.default_branch != default_branch:
            raise OnboardingError("default branch changed after registration")

    @staticmethod
    def _assert_contract_identity(project: Project, workflow: WorkflowConfig) -> None:
        if workflow.project.id != project.id:
            raise OnboardingError("default-branch workflow project id does not match registration")
        if workflow.project.repository.casefold() != project.github_identity.casefold():
            raise OnboardingError("default-branch workflow repository does not match registration")
        if workflow.project.default_branch != project.default_branch:
            raise OnboardingError("default-branch workflow branch does not match registration")
