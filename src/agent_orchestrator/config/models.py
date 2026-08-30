from __future__ import annotations

import re
from pathlib import PurePosixPath
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_IDENTIFIER = re.compile(r"^[a-z0-9][a-z0-9._-]{0,62}$")
_GITHUB_IDENTITY = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


def _safe_relative_path(value: str, *, allow_glob: bool = False) -> str:
    if not value or "\x00" in value or "\\" in value:
        raise ValueError("path must be a non-empty portable repository-relative path")
    if not allow_glob and any(character in value for character in "*?["):
        raise ValueError("glob characters are not allowed here")
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or path.parts[0] in ("", "."):
        raise ValueError("path must stay within the repository")
    return value


class CommandBase(StrictModel):
    id: str
    cwd: str = "."
    timeout_seconds: int = Field(default=300, ge=1, le=3_600)
    network: bool = False

    @field_validator("id")
    @classmethod
    def validate_id(cls, value: str) -> str:
        if not _IDENTIFIER.fullmatch(value):
            raise ValueError("command id must be a lowercase stable identifier")
        return value

    @field_validator("cwd")
    @classmethod
    def validate_cwd(cls, value: str) -> str:
        if value == ".":
            return value
        return _safe_relative_path(value)


class ArgvCommand(CommandBase):
    mode: Literal["argv"]
    argv: tuple[str, ...]

    @field_validator("argv")
    @classmethod
    def validate_argv(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value or any(not argument or "\x00" in argument for argument in value):
            raise ValueError("argv must contain non-empty arguments")
        return value


class ShellCommand(CommandBase):
    mode: Literal["shell"]
    script: str = Field(min_length=1, max_length=8_192)
    interpreter: Literal["/bin/sh", "/bin/bash"]

    @field_validator("script")
    @classmethod
    def reject_nul(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("shell script contains a NUL byte")
        return value


WorkflowCommand = Annotated[ArgvCommand | ShellCommand, Field(discriminator="mode")]


class ProjectConfig(StrictModel):
    id: str
    repository: str
    default_branch: str = Field(min_length=1, max_length=255)

    @field_validator("id")
    @classmethod
    def validate_id(cls, value: str) -> str:
        if not _IDENTIFIER.fullmatch(value):
            raise ValueError("project id must be a lowercase stable identifier")
        return value

    @field_validator("repository")
    @classmethod
    def validate_repository(cls, value: str) -> str:
        if not _GITHUB_IDENTITY.fullmatch(value):
            raise ValueError("repository must use owner/name form")
        return value


class SetupConfig(StrictModel):
    commands: tuple[WorkflowCommand, ...] = ()


class CheckConfig(StrictModel):
    required: tuple[WorkflowCommand, ...]
    unavailable: tuple[Literal["test", "lint", "typecheck", "build"], ...] = ()

    @model_validator(mode="after")
    def unique_command_ids(self) -> CheckConfig:
        ids = [command.id for command in self.required]
        if len(ids) != len(set(ids)):
            raise ValueError("required check ids must be unique")
        return self


class ReviewConfig(StrictModel):
    profile: Literal["backend", "automation", "skill", "documentation", "frontend"]
    instructions: tuple[str, ...] = Field(min_length=1)


class SandboxResources(StrictModel):
    cpus: int = Field(ge=1, le=32)
    memory_mb: int = Field(ge=512, le=65_536)
    disk_mb: int = Field(ge=1_024, le=262_144)


class SandboxConfig(StrictModel):
    engine: Literal["colima"]
    image: str = Field(min_length=1, max_length=255)
    mount: Literal["issue-worktree-only"]
    network_default: Literal["deny", "allow"] = "deny"
    resources: SandboxResources


class LimitsConfig(StrictModel):
    wall_time_seconds: int = Field(ge=60, le=86_400)
    max_output_bytes_per_command: int = Field(ge=1_024, le=10_485_760)
    max_retries_without_progress: int = Field(ge=1, le=10)


class PermissionsConfig(StrictModel):
    writable_paths: tuple[str, ...]
    denied_read_paths: tuple[str, ...] = ()
    denied_write_paths: tuple[str, ...]
    denied_command_tokens: tuple[str, ...] = ()
    external_writes: Literal["deny", "human-approved"] = "deny"
    github_credentials: Literal["supervisor-only"]

    @field_validator("writable_paths", "denied_read_paths", "denied_write_paths")
    @classmethod
    def validate_patterns(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        for value in values:
            _safe_relative_path(value, allow_glob=True)
        return values

    @field_validator("denied_command_tokens")
    @classmethod
    def validate_denied_tokens(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        if any(not value or any(character.isspace() for character in value) for value in values):
            raise ValueError("denied command tokens must be non-empty individual argv tokens")
        return values


class EvidenceProfile(StrictModel):
    logs: bool = False
    screenshots: bool = False
    video_when_interaction_changes: bool = False


class EvidenceConfig(StrictModel):
    required: tuple[
        Literal[
            "acceptance-trace",
            "changed-files",
            "command-results",
            "limitations",
            "human-review-steps",
        ],
        ...,
    ]
    profiles: dict[str, EvidenceProfile]


class WorkflowConfig(StrictModel):
    version: Literal[1]
    project: ProjectConfig
    setup: SetupConfig
    checks: CheckConfig
    review: ReviewConfig
    sandbox: SandboxConfig
    limits: LimitsConfig
    permissions: PermissionsConfig
    evidence: EvidenceConfig

    @model_validator(mode="after")
    def command_ids_are_globally_unique(self) -> WorkflowConfig:
        commands = (*self.setup.commands, *self.checks.required)
        ids = [command.id for command in commands]
        if len(ids) != len(set(ids)):
            raise ValueError("setup and check command ids must be globally unique")
        denied = self.permissions.denied_command_tokens
        for command in commands:
            if command.mode == "argv" and any(token in command.argv for token in denied):
                raise ValueError(f"command {command.id} contains a denied argv token")
            if command.mode == "shell" and any(token in command.script for token in denied):
                raise ValueError(f"command {command.id} contains denied shell text")
        return self
