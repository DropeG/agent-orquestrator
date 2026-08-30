from pathlib import Path

import pytest

from agent_orchestrator.config import WorkflowLoadError, load_workflow, loads_workflow
from agent_orchestrator.config.models import ArgvCommand, ShellCommand


def valid_yaml() -> str:
    return """
version: 1
project:
  id: zipp
  repository: DropeG/zipp
  default_branch: main
setup:
  commands:
    - id: setup
      mode: argv
      argv: [python3, -m, venv, venv]
checks:
  required:
    - id: unit
      mode: argv
      argv: [python3, -m, unittest]
  unavailable: [lint, typecheck, build]
review:
  profile: automation
  instructions: [Review the diff.]
sandbox:
  engine: colima
  image: example/python-node:1
  mount: issue-worktree-only
  network_default: deny
  resources: {cpus: 2, memory_mb: 2048, disk_mb: 4096}
limits:
  wall_time_seconds: 600
  max_output_bytes_per_command: 100000
  max_retries_without_progress: 3
permissions:
  writable_paths: [src/**]
  denied_read_paths: [.env]
  denied_write_paths: [.git/**, .env]
  denied_command_tokens: [--apply]
  external_writes: deny
  github_credentials: supervisor-only
evidence:
  required: [acceptance-trace, changed-files, command-results, limitations, human-review-steps]
  profiles:
    automation: {logs: true}
"""


def test_loads_strict_typed_workflow_with_explicit_argv() -> None:
    workflow = loads_workflow(valid_yaml())

    command = workflow.setup.commands[0]
    assert isinstance(command, ArgvCommand)
    assert command.argv == ("python3", "-m", "venv", "venv")


def test_shell_command_requires_explicit_interpreter() -> None:
    content = valid_yaml().replace(
        "mode: argv\n      argv: [python3, -m, unittest]",
        "mode: shell\n      script: python3 -m unittest",
    )

    with pytest.raises(WorkflowLoadError, match="interpreter"):
        loads_workflow(content)

    content = content.replace(
        "script: python3 -m unittest",
        "script: python3 -m unittest\n      interpreter: /bin/sh",
    )
    workflow = loads_workflow(content)
    assert isinstance(workflow.checks.required[0], ShellCommand)


@pytest.mark.parametrize(
    "replacement, message",
    [
        ("writable_paths: [src/**]", "writable_paths: [../outside]"),
        ("profile: automation", "profile: automation\n  surprise: true"),
        ("id: unit", "id: setup"),
    ],
)
def test_contract_rejects_unsafe_paths_unknown_keys_and_duplicate_ids(
    replacement: str, message: str
) -> None:
    with pytest.raises(WorkflowLoadError):
        loads_workflow(valid_yaml().replace(replacement, message))


def test_safe_loader_rejects_python_object_constructor() -> None:
    with pytest.raises(WorkflowLoadError, match="not valid YAML"):
        loads_workflow("!!python/object/apply:os.system ['echo unsafe']")


def test_declared_command_cannot_bypass_its_own_denied_token_policy() -> None:
    content = valid_yaml().replace(
        "argv: [python3, -m, unittest]", "argv: [python3, tool.py, --apply]"
    )

    with pytest.raises(WorkflowLoadError, match="denied argv token"):
        loads_workflow(content)


def test_file_loader_rejects_symlink_even_when_target_is_inside_repository(tmp_path: Path) -> None:
    contract = tmp_path / "workflow-real.yaml"
    contract.write_text(valid_yaml(), encoding="utf-8")
    link = tmp_path / "workflow.yaml"
    link.symlink_to(contract)

    with pytest.raises(WorkflowLoadError, match="symlink"):
        load_workflow(link, tmp_path)
