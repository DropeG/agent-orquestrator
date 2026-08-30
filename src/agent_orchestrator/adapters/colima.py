from __future__ import annotations

import os
import subprocess
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

CommandRunner = Callable[..., subprocess.CompletedProcess[str]]


class SandboxPolicyError(ValueError):
    """A container request exceeds the explicit sandbox allowlist."""


@dataclass(frozen=True, slots=True)
class RuntimeMount:
    source: Path
    target: PurePosixPath


@dataclass(frozen=True, slots=True)
class SandboxLimits:
    cpus: int
    memory_mb: int
    pids: int = 256

    def __post_init__(self) -> None:
        if not 1 <= self.cpus <= 32:
            raise SandboxPolicyError("CPU limit must be between 1 and 32")
        if not 512 <= self.memory_mb <= 65_536:
            raise SandboxPolicyError("memory limit must be between 512 and 65536 MiB")
        if not 16 <= self.pids <= 4_096:
            raise SandboxPolicyError("PID limit must be between 16 and 4096")


@dataclass(frozen=True, slots=True)
class SandboxResult:
    argv: tuple[str, ...]
    exit_code: int
    stdout: str
    stderr: str


class ColimaSandbox:
    """Runs one command in a hardened disposable container through Docker/Colima."""

    def __init__(
        self,
        *,
        worktree_root: Path,
        runtime_roots: Sequence[Path] = (),
        command_runner: CommandRunner = subprocess.run,
        docker_executable: str = "docker",
    ) -> None:
        self._worktree_root = self._validate_allowlist_root(worktree_root, "worktree")
        self._runtime_roots = tuple(
            self._validate_allowlist_root(root, "runtime") for root in runtime_roots
        )
        self._run = command_runner
        self._docker = docker_executable

    def execute(
        self,
        *,
        image: str,
        worktree: Path,
        command: Sequence[str],
        limits: SandboxLimits,
        runtime_mounts: Sequence[RuntimeMount] = (),
        network: bool = False,
        timeout_seconds: int = 300,
        safe_environment: Mapping[str, str] | None = None,
    ) -> SandboxResult:
        if not 1 <= timeout_seconds <= 86_400:
            raise SandboxPolicyError("timeout must be between 1 and 86400 seconds")
        workspace = self._validate_worktree(worktree)
        argv = self.build_argv(
            image=image,
            worktree=workspace,
            command=command,
            limits=limits,
            runtime_mounts=runtime_mounts,
            network=network,
            safe_environment=safe_environment,
        )
        completed = self._run(
            argv,
            capture_output=True,
            text=True,
            check=False,
            shell=False,
            timeout=timeout_seconds,
            env=self._docker_client_environment(),
        )
        return SandboxResult(
            tuple(command), completed.returncode, completed.stdout, completed.stderr
        )

    def build_argv(
        self,
        *,
        image: str,
        worktree: Path,
        command: Sequence[str],
        limits: SandboxLimits,
        runtime_mounts: Sequence[RuntimeMount] = (),
        network: bool = False,
        safe_environment: Mapping[str, str] | None = None,
    ) -> tuple[str, ...]:
        workspace = self._validate_worktree(worktree)
        self._validate_image_and_command(image, command)
        mounts = [
            f"type=bind,src={workspace},dst=/workspace",
            *[self._runtime_mount_argument(mount, workspace) for mount in runtime_mounts],
        ]
        argv: list[str] = [
            self._docker,
            "run",
            "--rm",
            "--init",
            "--pull",
            "never",
            "--read-only",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--pids-limit",
            str(limits.pids),
            "--cpus",
            str(limits.cpus),
            "--memory",
            f"{limits.memory_mb}m",
            "--network",
            "bridge" if network else "none",
            "--user",
            f"{os.getuid()}:{os.getgid()}",
            "--workdir",
            "/workspace",
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,nodev,size=64m",
        ]
        for mount in mounts:
            argv.extend(("--mount", mount))
        environment = {"HOME": "/tmp/agent-home", "PATH": "/usr/local/bin:/usr/bin:/bin"}
        if safe_environment:
            environment.update(self._validated_environment(safe_environment))
        for key, value in sorted(environment.items()):
            argv.extend(("--env", f"{key}={value}"))
        argv.extend((image, *command))
        return tuple(argv)

    def _validate_worktree(self, worktree: Path) -> Path:
        resolved = worktree.expanduser().resolve()
        if (
            not resolved.is_dir()
            or resolved == self._worktree_root
            or not resolved.is_relative_to(self._worktree_root)
            or "," in str(resolved)
        ):
            raise SandboxPolicyError("worktree must be an existing precise directory")
        return resolved

    @staticmethod
    def _validate_image_and_command(image: str, command: Sequence[str]) -> None:
        if (
            not image
            or image.startswith("-")
            or any(character.isspace() for character in image)
            or "\x00" in image
        ):
            raise SandboxPolicyError("image must be one explicit local image reference")
        if not command or any(not item or "\x00" in item for item in command):
            raise SandboxPolicyError("command must be a non-empty argv sequence")

    def _runtime_mount_argument(self, mount: RuntimeMount, workspace: Path) -> str:
        source = mount.source.expanduser().resolve()
        target = mount.target
        home = Path.home().resolve()
        forbidden_sources = {
            Path("/"),
            home,
            home.parent,
            Path("/var/run/docker.sock"),
            Path.home() / ".docker",
            Path.home() / ".colima",
        }
        sensitive_roots = (home / ".docker", home / ".colima", home / ".ssh")
        allowlisted = any(
            source == root or source.is_relative_to(root) for root in self._runtime_roots
        )
        if (
            not source.exists()
            or not allowlisted
            or source in forbidden_sources
            or source == workspace
            or any(source.is_relative_to(root) for root in sensitive_roots)
            or "," in str(source)
        ):
            raise SandboxPolicyError(
                "runtime mount source is missing, broad, duplicated, or sensitive"
            )
        runtime_root = PurePosixPath("/runtime")
        if not target.is_absolute() or ".." in target.parts or "," in str(target):
            raise SandboxPolicyError("runtime mount target must be an absolute container path")
        if target == runtime_root or not target.is_relative_to(runtime_root):
            raise SandboxPolicyError("runtime mount target must be below /runtime")
        return f"type=bind,src={source},dst={target},readonly"

    @staticmethod
    def _validate_allowlist_root(root: Path, kind: str) -> Path:
        resolved = root.expanduser().resolve()
        home = Path.home().resolve()
        sensitive = (home / ".docker", home / ".colima", home / ".ssh")
        if (
            not resolved.is_dir()
            or resolved in {Path("/"), home, home.parent}
            or len(resolved.parts) < 3
            or any(resolved == item or resolved.is_relative_to(item) for item in sensitive)
            or "," in str(resolved)
        ):
            raise SandboxPolicyError(f"{kind} allowlist root is missing, broad, or sensitive")
        return resolved

    @staticmethod
    def _validated_environment(environment: Mapping[str, str]) -> dict[str, str]:
        allowed = {"CI", "LANG", "LC_ALL", "TZ"}
        if set(environment) - allowed:
            raise SandboxPolicyError(
                "only explicitly safe, non-credential environment keys are allowed"
            )
        if any("\x00" in key or "\x00" in value for key, value in environment.items()):
            raise SandboxPolicyError("environment values cannot contain NUL bytes")
        return dict(environment)

    @staticmethod
    def _docker_client_environment() -> dict[str, str]:
        """Pass only variables needed to find the CLI and selected Docker context."""

        allowed = ("PATH", "DOCKER_HOST", "DOCKER_CONTEXT")
        return {key: os.environ[key] for key in allowed if key in os.environ}
