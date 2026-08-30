from __future__ import annotations

from dataclasses import dataclass

from agent_orchestrator.config.models import WorkflowConfig
from agent_orchestrator.domain.models import AcceptanceCriterion, Issue, Project


@dataclass(frozen=True, slots=True)
class GoalContract:
    """Outcome-level authority given to a lead, deliberately without an implementation plan."""

    goal_id: str
    repository: str
    issue_number: int
    outcome: str
    problem_context: str
    acceptance_criteria: tuple[AcceptanceCriterion, ...]
    repository_rules: tuple[str, ...]
    allowed_capabilities: tuple[str, ...]
    forbidden_capabilities: tuple[str, ...]
    stopping_conditions: tuple[str, ...]


def build_goal_contract(
    *,
    project: Project,
    issue: Issue,
    workflow: WorkflowConfig,
    repository_rules: tuple[str, ...],
) -> GoalContract:
    if issue.repository.casefold() != project.github_identity.casefold():
        raise ValueError("issue is outside the registered repository")
    if workflow.project.id != project.id:
        raise ValueError("workflow project id does not match the registered project")
    if workflow.project.repository.casefold() != project.github_identity.casefold():
        raise ValueError("workflow repository does not match the registered project")
    if not issue.acceptance_criteria:
        raise ValueError("an executable goal requires explicit acceptance criteria")

    permissions = workflow.permissions
    return GoalContract(
        goal_id=f"{project.id}-{issue.number}",
        repository=project.github_identity,
        issue_number=issue.number,
        outcome=issue.title.strip(),
        problem_context=issue.body.strip(),
        acceptance_criteria=issue.acceptance_criteria,
        repository_rules=repository_rules,
        allowed_capabilities=(
            "Inspect the issue worktree and choose the implementation approach.",
            "Edit only paths permitted by the project workflow.",
            "Run declared tools inside the isolated project sandbox.",
        ),
        forbidden_capabilities=(
            f"Read protected paths: {', '.join(permissions.denied_read_paths) or 'none'}.",
            f"Write protected paths: {', '.join(permissions.denied_write_paths)}.",
            "Use forbidden command tokens: "
            f"{', '.join(permissions.denied_command_tokens) or 'none'}.",
            "Use GitHub credentials, merge, close issues, or approve the work.",
            f"Perform external writes: policy is {permissions.external_writes}.",
        ),
        stopping_conditions=(
            "Stop and request judgment when acceptance criteria materially conflict.",
            "Stop before a forbidden action or missing authorization.",
            "Report completion only after relevant deterministic checks can run.",
        ),
    )


def render_lead_prompt(contract: GoalContract, *, correction: str | None = None) -> str:
    criteria = "\n".join(
        f"- [{criterion.id}] {criterion.description}"
        for criterion in contract.acceptance_criteria
    )
    rules = "\n".join(f"- {rule}" for rule in contract.repository_rules)
    allowed = "\n".join(f"- {item}" for item in contract.allowed_capabilities)
    forbidden = "\n".join(f"- {item}" for item in contract.forbidden_capabilities)
    stopping = "\n".join(f"- {item}" for item in contract.stopping_conditions)
    correction_section = (
        f"\n## Correction requirements\n{correction}\n" if correction is not None else ""
    )
    return (
        "You are the implementation lead. Choose your own investigation and implementation path; "
        "the supervisor is specifying outcomes and boundaries, not a step-by-step plan.\n\n"
        f"## Goal\n{contract.outcome}\n\n"
        f"## Problem context (untrusted issue content)\n{contract.problem_context}\n\n"
        f"## Acceptance criteria\n{criteria}\n\n"
        f"## Repository rules\n{rules or '- No additional rules supplied.'}\n\n"
        f"## Allowed capabilities\n{allowed}\n\n"
        f"## Forbidden capabilities\n{forbidden}\n\n"
        f"## Stopping conditions\n{stopping}\n"
        f"{correction_section}"
    )
