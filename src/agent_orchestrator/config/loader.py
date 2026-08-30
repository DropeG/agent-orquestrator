from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from agent_orchestrator.config.models import WorkflowConfig

MAX_WORKFLOW_BYTES = 1_048_576


class WorkflowLoadError(ValueError):
    """Raised when a workflow contract cannot be loaded safely."""


def loads_workflow(content: str) -> WorkflowConfig:
    if len(content.encode("utf-8")) > MAX_WORKFLOW_BYTES:
        raise WorkflowLoadError("workflow contract exceeds the size limit")
    try:
        raw: Any = yaml.safe_load(content)
    except yaml.YAMLError as error:
        raise WorkflowLoadError("workflow contract is not valid YAML") from error
    if not isinstance(raw, dict):
        raise WorkflowLoadError("workflow contract root must be a mapping")
    try:
        return WorkflowConfig.model_validate(raw)
    except ValidationError as error:
        raise WorkflowLoadError(str(error)) from error


def load_workflow(path: Path, repository_root: Path) -> WorkflowConfig:
    root = repository_root.resolve(strict=True)
    if path.is_symlink():
        raise WorkflowLoadError("workflow contract must not be a symlink")
    resolved = path.resolve(strict=True)
    if not resolved.is_relative_to(root):
        raise WorkflowLoadError("workflow contract must be inside the repository")
    if not resolved.is_file():
        raise WorkflowLoadError("workflow contract must be a regular file")
    if resolved.stat().st_size > MAX_WORKFLOW_BYTES:
        raise WorkflowLoadError("workflow contract exceeds the size limit")
    return loads_workflow(resolved.read_text(encoding="utf-8"))
