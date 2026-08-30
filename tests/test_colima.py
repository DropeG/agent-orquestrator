from __future__ import annotations

import os
import subprocess
from collections.abc import Sequence
from pathlib import Path, PurePosixPath
from typing import Any

import pytest

from agent_orchestrator.adapters.colima import (
    ColimaSandbox,
    RuntimeMount,
    SandboxLimits,
    SandboxPolicyError,
)


class RunSpy:
    def __init__(self) -> None:
        self.argv: tuple[str, ...] | None = None
        self.kwargs: dict[str, Any] = {}

    def __call__(self, argv: Sequence[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        self.argv = tuple(argv)
        self.kwargs = kwargs
        return subprocess.CompletedProcess(argv, 0, "ok\n", "")


def test_container_command_is_hardened_and_does_not_inherit_host_authority(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    worktree_root = tmp_path / "worktrees"
    worktree = worktree_root / "fixture"
    runtime = tmp_path / "runtime.bin"
    worktree.mkdir(parents=True)
    runtime.write_text("runtime")
    monkeypatch.setenv("GITHUB_TOKEN", "secret")
    monkeypatch.setenv("SHOPIFY_ACCESS_TOKEN", "secret")
    spy = RunSpy()
    sandbox = ColimaSandbox(
        worktree_root=worktree_root,
        runtime_roots=(tmp_path,),
        command_runner=spy,
    )

    result = sandbox.execute(
        image="alpine:3.20",
        worktree=worktree,
        command=("sh", "-c", "printf harmless"),
        limits=SandboxLimits(cpus=2, memory_mb=1024, pids=64),
        runtime_mounts=(RuntimeMount(runtime, PurePosixPath("/runtime/tool")),),
    )

    assert result.exit_code == 0
    assert spy.argv is not None
    argv = spy.argv
    assert argv[:2] == ("docker", "run")
    assert "--read-only" in argv
    assert argv[argv.index("--network") : argv.index("--network") + 2] == ("--network", "none")
    assert argv[argv.index("--cap-drop") : argv.index("--cap-drop") + 2] == ("--cap-drop", "ALL")
    assert "type=bind,src=" + str(worktree.resolve()) + ",dst=/workspace" in argv
    assert "type=bind,src=" + str(runtime.resolve()) + ",dst=/runtime/tool,readonly" in argv
    rendered = "\0".join(argv)
    assert str(Path.home()) not in rendered
    assert "docker.sock" not in rendered
    assert "GITHUB_TOKEN" not in rendered
    assert "SHOPIFY_ACCESS_TOKEN" not in rendered
    assert spy.kwargs["shell"] is False
    assert set(spy.kwargs["env"]) <= {"PATH", "DOCKER_HOST", "DOCKER_CONTEXT"}


@pytest.mark.parametrize("broad", [Path("/"), Path.home(), Path.home().parent])
def test_worktree_mount_rejects_broad_paths(broad: Path, tmp_path: Path) -> None:
    allowed_root = tmp_path / "agent-worktrees"
    allowed_root.mkdir(parents=True, exist_ok=True)
    with pytest.raises(SandboxPolicyError, match=r"precise|broad"):
        ColimaSandbox(worktree_root=allowed_root).build_argv(
            image="alpine:3.20",
            worktree=broad,
            command=("true",),
            limits=SandboxLimits(1, 512),
        )


def test_runtime_mount_rejects_docker_socket_and_protected_targets(tmp_path: Path) -> None:
    worktree_root = tmp_path / "worktrees"
    worktree = worktree_root / "fixture"
    worktree.mkdir(parents=True)
    socket = Path.home() / ".colima/default/docker.sock"

    with pytest.raises(SandboxPolicyError, match="sensitive"):
        ColimaSandbox(worktree_root=worktree_root, runtime_roots=(tmp_path,)).build_argv(
            image="alpine:3.20",
            worktree=worktree,
            command=("true",),
            limits=SandboxLimits(1, 512),
            runtime_mounts=(RuntimeMount(socket, PurePosixPath("/runtime/socket")),),
        )

    with pytest.raises(SandboxPolicyError, match="below /runtime"):
        ColimaSandbox(worktree_root=worktree_root, runtime_roots=(tmp_path,)).build_argv(
            image="alpine:3.20",
            worktree=worktree,
            command=("true",),
            limits=SandboxLimits(1, 512),
            runtime_mounts=(RuntimeMount(tmp_path, PurePosixPath("/workspace")),),
        )


def test_environment_allowlist_rejects_tokens(tmp_path: Path) -> None:
    worktree_root = tmp_path / "worktrees"
    worktree = worktree_root / "fixture"
    worktree.mkdir(parents=True)

    with pytest.raises(SandboxPolicyError, match="environment"):
        ColimaSandbox(worktree_root=worktree_root).build_argv(
            image="alpine:3.20",
            worktree=worktree,
            command=("true",),
            limits=SandboxLimits(1, 512),
            safe_environment={"GITHUB_TOKEN": "secret"},
        )


def test_worktree_and_runtime_mounts_cannot_escape_their_roots(tmp_path: Path) -> None:
    worktree_root = tmp_path / "worktrees"
    valid_worktree = worktree_root / "fixture"
    outside_repository = tmp_path / "other-repository"
    runtime_root = tmp_path / "approved-runtime"
    unapproved_runtime = tmp_path / "unapproved-runtime.bin"
    valid_worktree.mkdir(parents=True)
    outside_repository.mkdir()
    runtime_root.mkdir()
    unapproved_runtime.write_text("not allowlisted")
    sandbox = ColimaSandbox(worktree_root=worktree_root, runtime_roots=(runtime_root,))

    with pytest.raises(SandboxPolicyError, match="precise"):
        sandbox.build_argv(
            image="alpine:3.20",
            worktree=outside_repository,
            command=("true",),
            limits=SandboxLimits(1, 512),
        )
    with pytest.raises(SandboxPolicyError, match=r"missing|broad"):
        sandbox.build_argv(
            image="alpine:3.20",
            worktree=valid_worktree,
            command=("true",),
            limits=SandboxLimits(1, 512),
            runtime_mounts=(
                RuntimeMount(unapproved_runtime, PurePosixPath("/runtime/unapproved")),
            ),
        )


def test_invalid_timeout_fails_before_starting_docker(tmp_path: Path) -> None:
    worktree_root = tmp_path / "worktrees"
    worktree = worktree_root / "fixture"
    worktree.mkdir(parents=True)
    spy = RunSpy()

    with pytest.raises(SandboxPolicyError, match="timeout"):
        ColimaSandbox(worktree_root=worktree_root, command_runner=spy).execute(
            image="alpine:3.20",
            worktree=worktree,
            command=("true",),
            limits=SandboxLimits(1, 512),
            timeout_seconds=0,
        )

    assert spy.argv is None


def test_argv_does_not_interpret_shell_metacharacters(tmp_path: Path) -> None:
    worktree_root = tmp_path / "worktrees"
    worktree = worktree_root / "fixture"
    worktree.mkdir(parents=True)
    command = ("printf", "%s", "$(touch /tmp/escaped); rm -rf /")

    argv = ColimaSandbox(worktree_root=worktree_root).build_argv(
        image="alpine:3.20",
        worktree=worktree,
        command=command,
        limits=SandboxLimits(1, 512),
    )

    assert argv[-len(command) :] == command
    assert "--privileged" not in argv
    assert "/var/run/docker.sock" not in "\0".join(argv)


def test_container_user_is_host_numeric_identity_not_a_home_mount(tmp_path: Path) -> None:
    worktree_root = tmp_path / "worktrees"
    worktree = worktree_root / "fixture"
    worktree.mkdir(parents=True)
    argv = ColimaSandbox(worktree_root=worktree_root).build_argv(
        image="alpine:3.20",
        worktree=worktree,
        command=("true",),
        limits=SandboxLimits(1, 512),
    )

    index = argv.index("--user")
    assert argv[index + 1] == f"{os.getuid()}:{os.getgid()}"
