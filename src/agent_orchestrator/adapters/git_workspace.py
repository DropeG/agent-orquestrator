from __future__ import annotations

import re
import subprocess
from collections.abc import Callable
from pathlib import Path

from agent_orchestrator.domain.models import Goal, Project

CommandRunner = Callable[..., subprocess.CompletedProcess[str]]
_PROJECT_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{0,62}$")


class WorkspaceSafetyError(RuntimeError):
    """A workspace operation resolved outside its precise allowlisted target."""


class GitWorkspace:
    """Host-only Git worktree manager with deterministic, exact targets."""

    def __init__(
        self,
        worktree_root: Path,
        *,
        command_runner: CommandRunner = subprocess.run,
    ) -> None:
        root = worktree_root.expanduser().resolve()
        self._assert_safe_root(root)
        self.root = root
        self._run = command_runner

    async def ensure(self, project: Project, issue_number: int) -> tuple[str, Path]:
        repository = self._validated_repository(project)
        branch, target = self._identity(project.id, issue_number)
        self.root.mkdir(parents=True, exist_ok=True)

        if target.exists():
            self._validate_existing(repository, branch, target)
            return branch, target

        branch_exists = (
            self._git(
                repository,
                "show-ref",
                "--verify",
                "--quiet",
                f"refs/heads/{branch}",
                allow_failure=True,
            ).returncode
            == 0
        )
        if branch_exists:
            self._git(repository, "worktree", "add", "--", str(target), branch)
        else:
            self._git(
                repository,
                "worktree",
                "add",
                "-b",
                branch,
                "--",
                str(target),
                project.default_branch,
            )
        self._validate_existing(repository, branch, target)
        return branch, target

    async def reconcile(self, goal: Goal) -> bool:
        expected_branch, expected_path = self._identity(goal.project_id, goal.issue_number)
        if goal.branch != expected_branch or goal.workspace.resolve() != expected_path:
            return False
        if not expected_path.is_dir():
            return False
        branch = self._run_git(
            expected_path,
            ("rev-parse", "--abbrev-ref", "HEAD"),
            allow_failure=True,
        )
        return branch.returncode == 0 and branch.stdout.strip() == expected_branch

    async def cleanup(self, goal: Goal) -> tuple[Path, ...]:
        expected_branch, target = self._identity(goal.project_id, goal.issue_number)
        if goal.branch != expected_branch or goal.workspace.resolve() != target:
            raise WorkspaceSafetyError(
                "cleanup target does not match the deterministic goal workspace"
            )
        if not target.exists():
            return ()
        repository = self._repository_for_worktree(target)
        dirty = self._run_git(target, ("status", "--porcelain"))
        if dirty.stdout.strip():
            raise WorkspaceSafetyError("refusing to remove a worktree with uncommitted changes")
        self._git(repository, "worktree", "remove", "--", str(target))
        return (target,)

    def _validated_repository(self, project: Project) -> Path:
        repository = project.local_path.expanduser().resolve()
        if not repository.is_dir():
            raise WorkspaceSafetyError(f"repository does not exist: {repository}")
        top = self._run_git(repository, ("rev-parse", "--show-toplevel"))
        if Path(top.stdout.strip()).resolve() != repository:
            raise WorkspaceSafetyError("registered local path is not the repository root")
        if repository == self.root or self.root.is_relative_to(repository):
            raise WorkspaceSafetyError("worktree root must be outside the registered checkout")
        return repository

    def _identity(self, project_id: str, issue_number: int) -> tuple[str, Path]:
        if not _PROJECT_ID.fullmatch(project_id) or issue_number < 1:
            raise WorkspaceSafetyError("invalid project id or issue number")
        branch = f"agent/{project_id}/issue-{issue_number}"
        target = (self.root / project_id / f"issue-{issue_number}").resolve()
        if not target.is_relative_to(self.root) or target == self.root:
            raise WorkspaceSafetyError("resolved worktree escaped the configured root")
        return branch, target

    def _validate_existing(self, repository: Path, branch: str, target: Path) -> None:
        top = self._run_git(target, ("rev-parse", "--show-toplevel"))
        current = self._run_git(target, ("rev-parse", "--abbrev-ref", "HEAD"))
        if Path(top.stdout.strip()).resolve() != target or current.stdout.strip() != branch:
            raise WorkspaceSafetyError("existing target is not the expected issue worktree")
        listing = self._git(repository, "worktree", "list", "--porcelain")
        if f"worktree {target}\n" not in listing.stdout:
            raise WorkspaceSafetyError("worktree is not registered with the project repository")

    def _repository_for_worktree(self, target: Path) -> Path:
        common = self._run_git(target, ("rev-parse", "--git-common-dir"))
        common_path = Path(common.stdout.strip())
        if not common_path.is_absolute():
            common_path = (target / common_path).resolve()
        repository = common_path.resolve().parent
        top = self._run_git(repository, ("rev-parse", "--show-toplevel"))
        return Path(top.stdout.strip()).resolve()

    def _git(
        self,
        repository: Path,
        *args: str,
        allow_failure: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        return self._run_git(repository, args, allow_failure=allow_failure)

    def _run_git(
        self,
        cwd: Path,
        args: tuple[str, ...],
        *,
        allow_failure: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        completed = self._run(
            ("git", "-C", str(cwd), *args),
            capture_output=True,
            text=True,
            check=False,
            shell=False,
        )
        if completed.returncode != 0 and not allow_failure:
            raise RuntimeError(completed.stderr.strip() or f"git command failed: {args[0]}")
        return completed

    @staticmethod
    def _assert_safe_root(root: Path) -> None:
        home = Path.home().resolve()
        if root in {Path("/"), home, home.parent} or len(root.parts) < 3 or "\n" in str(root):
            raise WorkspaceSafetyError("worktree root is too broad for targeted cleanup")
