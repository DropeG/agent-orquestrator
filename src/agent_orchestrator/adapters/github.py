from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from agent_orchestrator.domain.models import Goal, Issue, Project

HUMAN_LABELS = frozenset(
    {"agent:ready", "agent:changes-requested", "agent:approved"}
)
OPERATIONAL_LABELS = frozenset({"agent:working", "agent:blocked", "agent:review"})
ALL_AGENT_LABELS = HUMAN_LABELS | OPERATIONAL_LABELS | {"agent:draft"}


class GitHubPolicyError(PermissionError):
    """Raised before any out-of-policy GitHub request is attempted."""


@dataclass(frozen=True, slots=True)
class PullRequestSnapshot:
    number: int
    state: str
    head: str
    body: str
    html_url: str


class DraftPayload(Protocol):
    @property
    def title(self) -> str: ...

    def render_body(self) -> str: ...


class GitHubTracker:
    """Narrow REST adapter whose authority is smaller than its token's authority."""

    def __init__(
        self,
        *,
        token: str,
        registered_projects: dict[str, Project],
        client: httpx.AsyncClient | None = None,
        branch_publisher: Callable[[Goal], Awaitable[None]] | None = None,
        api_url: str = "https://api.github.com",
    ) -> None:
        if not token:
            raise ValueError("a supervisor-owned GitHub token is required")
        self._projects = registered_projects
        self._publisher = branch_publisher
        self._client = client or httpx.AsyncClient(
            base_url=api_url,
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {token}",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "agent-orchestrator/0.1",
            },
            timeout=30,
        )

    async def close(self) -> None:
        await self._client.aclose()

    def _assert_project(self, project: Project) -> None:
        registered = self._projects.get(project.id)
        matches_identity = (
            registered is not None
            and registered.github_identity.lower() == project.github_identity.lower()
        )
        if not matches_identity:
            raise GitHubPolicyError(f"unregistered repository: {project.github_identity}")

    def _repo_path(self, project: Project, suffix: str = "") -> str:
        self._assert_project(project)
        base = f"/repos/{project.github_owner}/{project.github_name}"
        return f"{base}/{suffix.lstrip('/')}" if suffix else base

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        response = await self._client.request(method, path, **kwargs)
        response.raise_for_status()
        if response.status_code == 204:
            return None
        return response.json()

    async def repository_identity(self, project: Project) -> tuple[str, str]:
        data = await self._request("GET", self._repo_path(project))
        return str(data["full_name"]), str(data["default_branch"])

    async def get_issue(self, project: Project, issue_number: int) -> Issue:
        if issue_number < 1:
            raise GitHubPolicyError("issue number must be positive")
        path = self._repo_path(project, f"issues/{issue_number}")
        data = await self._request("GET", path)
        comments = await self.issue_comments(project, issue_number)
        labels = frozenset(
            str(label["name"] if isinstance(label, dict) else label)
            for label in data.get("labels", [])
        )
        return Issue(
            repository=project.github_identity,
            number=int(data["number"]),
            title=str(data["title"]),
            body=str(data.get("body") or ""),
            labels=labels,
            comments=comments,
        )

    async def find_ready_issue(self, project: Project) -> Issue | None:
        path = self._repo_path(project, "issues")
        data = await self._request(
            "GET", path, params={"state": "open", "labels": "agent:ready", "per_page": 10}
        )
        for candidate in data:
            if "pull_request" not in candidate:
                return await self.get_issue(project, int(candidate["number"]))
        return None

    async def upsert_draft_issue(
        self,
        project: Project,
        draft: DraftPayload,
        issue_number: int | None = None,
    ) -> int:
        """Create or update a non-executable draft without crossing ready authority."""
        body = draft.render_body()
        if issue_number is None:
            path = self._repo_path(project, "issues")
            data = await self._request(
                "POST",
                path,
                json={"title": draft.title, "body": body, "labels": ["agent:draft"]},
            )
            return int(data["number"])

        issue = await self.get_issue(project, issue_number)
        if issue.repository.casefold() != project.github_identity.casefold():
            raise GitHubPolicyError("draft issue does not belong to the registered project")
        if issue.labels & HUMAN_LABELS:
            raise GitHubPolicyError(
                "an authorized or reviewed issue cannot be rewritten as a draft"
            )
        path = self._repo_path(project, f"issues/{issue_number}")
        await self._request("PATCH", path, json={"title": draft.title, "body": body})
        preserved = issue.labels - ALL_AGENT_LABELS
        label_path = self._repo_path(project, f"issues/{issue_number}/labels")
        await self._request("PUT", label_path, json={"labels": sorted(preserved | {"agent:draft"})})
        return issue_number

    async def issue_comments(self, project: Project, issue_number: int) -> tuple[str, ...]:
        path = self._repo_path(project, f"issues/{issue_number}/comments")
        data = await self._request("GET", path, params={"per_page": 100})
        return tuple(str(comment.get("body") or "") for comment in data)

    async def pull_request_reviews(
        self, project: Project, pull_request_number: int
    ) -> tuple[dict[str, Any], ...]:
        path = self._repo_path(project, f"pulls/{pull_request_number}/reviews")
        data = await self._request("GET", path, params={"per_page": 100})
        return tuple(dict(review) for review in data)

    async def branch_exists(self, project: Project, branch: str) -> bool:
        if not branch.startswith("agent/"):
            raise GitHubPolicyError("only deterministic agent branches may be inspected")
        path = self._repo_path(project, f"branches/{branch}")
        response = await self._client.get(path)
        if response.status_code == 404:
            return False
        response.raise_for_status()
        return True

    async def pull_request_for_branch(
        self, project: Project, branch: str
    ) -> PullRequestSnapshot | None:
        if not branch.startswith("agent/"):
            raise GitHubPolicyError("only deterministic agent branches may be inspected")
        path = self._repo_path(project, "pulls")
        data = await self._request(
            "GET",
            path,
            params={"state": "all", "head": f"{project.github_owner}:{branch}", "per_page": 10},
        )
        if not data:
            return None
        item = data[0]
        return PullRequestSnapshot(
            number=int(item["number"]),
            state=str(item["state"]),
            head=str(item["head"]["ref"]),
            body=str(item.get("body") or ""),
            html_url=str(item["html_url"]),
        )

    async def set_operational_label(
        self, project: Project, issue_number: int, label: str
    ) -> None:
        if label not in OPERATIONAL_LABELS:
            raise GitHubPolicyError(f"label is not supervisor-managed: {label}")
        issue = await self.get_issue(project, issue_number)
        preserved = issue.labels - ALL_AGENT_LABELS
        desired = sorted(preserved | {label})
        path = self._repo_path(project, f"issues/{issue_number}/labels")
        await self._request("PUT", path, json={"labels": desired})

    async def post_milestone(
        self,
        project: Project,
        issue_number: int,
        body: str,
        idempotency_key: str,
    ) -> None:
        marker = f"<!-- agent-orchestrator:{idempotency_key} -->"
        comments = await self.issue_comments(project, issue_number)
        if any(marker in comment for comment in comments):
            return
        path = self._repo_path(project, f"issues/{issue_number}/comments")
        await self._request("POST", path, json={"body": f"{body}\n\n{marker}"})

    async def publish_branch(self, goal: Goal, idempotency_key: str) -> None:
        del idempotency_key
        project = self._projects.get(goal.project_id)
        if project is None:
            raise GitHubPolicyError(f"unregistered project: {goal.project_id}")
        expected_branch = f"agent/{project.id}/issue-{goal.issue_number}"
        if goal.branch != expected_branch:
            raise GitHubPolicyError("goal branch does not match the deterministic issue branch")
        if await self.branch_exists(project, goal.branch):
            return
        if self._publisher is None:
            raise RuntimeError("host branch publisher is not configured")
        await self._publisher(goal)

    async def ensure_pull_request(
        self,
        goal: Goal,
        title: str,
        body: str,
        idempotency_key: str,
    ) -> int:
        del idempotency_key
        project = self._projects.get(goal.project_id)
        if project is None:
            raise GitHubPolicyError(f"unregistered project: {goal.project_id}")
        expected_branch = f"agent/{project.id}/issue-{goal.issue_number}"
        if goal.branch != expected_branch:
            raise GitHubPolicyError("pull request branch does not match the active issue")
        existing = await self.pull_request_for_branch(project, goal.branch)
        if existing is not None:
            path = self._repo_path(project, f"pulls/{existing.number}")
            await self._request("PATCH", path, json={"title": title, "body": body})
            return existing.number
        path = self._repo_path(project, "pulls")
        data = await self._request(
            "POST",
            path,
            json={
                "title": title,
                "body": body,
                "head": goal.branch,
                "base": project.default_branch,
                "draft": False,
            },
        )
        return int(data["number"])

    async def forbidden_operation(self, operation: str) -> None:
        raise GitHubPolicyError(f"GitHub operation is never allowed: {operation}")
