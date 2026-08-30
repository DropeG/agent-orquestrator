from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from agent_orchestrator.adapters.codex import probe_codex_isolation
from agent_orchestrator.adapters.colima import ColimaSandbox, SandboxLimits


def test_real_codex_container_is_fail_closed_on_this_machine() -> None:
    if os.environ.get("RUN_CODEX_CONTAINER_SPIKE") != "1":
        pytest.skip("set RUN_CODEX_CONTAINER_SPIKE=1 to run the real Colima gate")

    repository = Path(__file__).parents[2]
    worktree_root = repository / ".tmp" / "integration-worktrees"
    runtime_root = repository / ".tmp" / "integration-runtime"
    workspace = worktree_root / "harmless"
    runner_state = runtime_root / "runner-state"
    shutil.rmtree(worktree_root, ignore_errors=True)
    shutil.rmtree(runtime_root, ignore_errors=True)
    worktree_root.mkdir(parents=True)
    runner_state.mkdir(parents=True)
    shutil.copytree(repository / "tests" / "fixtures" / "harmless_repo", workspace)
    (runner_state / "auth-canary").touch()
    sandbox = ColimaSandbox(worktree_root=worktree_root, runtime_roots=(runtime_root,))

    try:
        report = probe_codex_isolation(
            sandbox=sandbox,
            image="agent-orchestrator/codex-runner:spike",
            worktree=workspace,
            runner_state=runner_state,
            limits=SandboxLimits(cpus=1, memory_mb=1024, pids=128),
        )
    finally:
        shutil.rmtree(worktree_root, ignore_errors=True)
        shutil.rmtree(runtime_root, ignore_errors=True)

    assert not report.passed
    assert report.blocker == "linux_user_namespace_unavailable"
