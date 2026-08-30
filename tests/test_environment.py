from __future__ import annotations

import json
import subprocess
from collections.abc import Sequence
from typing import Any

from agent_orchestrator.adapters.environment import EnvironmentDoctor


class CommandStub:
    def __init__(self, responses: dict[tuple[str, ...], subprocess.CompletedProcess[str]]) -> None:
        self.responses = responses
        self.calls: list[tuple[tuple[str, ...], dict[str, Any]]] = []

    def __call__(self, argv: Sequence[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        key = tuple(argv)
        self.calls.append((key, kwargs))
        return self.responses[key]


def completed(
    argv: tuple[str, ...], stdout: str = "", returncode: int = 0
) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(argv, returncode, stdout, "")


def test_doctor_reports_running_colima_resources_without_installing() -> None:
    status = ("colima", "status", "--json")
    info = ("docker", "info", "--format", "{{.OSType}}")
    image = ("docker", "image", "inspect", "python:3.12-alpine")
    runner = CommandStub(
        {
            status: completed(
                status,
                json.dumps({"cpu": 4, "memory": 8 * 1024**3, "runtime": "docker"}),
            ),
            info: completed(info, "linux\n"),
            image: completed(image, "[]"),
        }
    )
    doctor = EnvironmentDoctor(which=lambda name: f"/opt/bin/{name}", command_runner=runner)

    report = doctor.inspect(
        required_cpus=4,
        required_memory_mb=8 * 1024,
        required_images=("python:3.12-alpine",),
    )

    assert report.ready
    assert all(call[1]["shell"] is False for call in runner.calls)
    assert all(
        call[0][0] not in {"brew install", "colima start", "docker pull"} for call in runner.calls
    )


def test_doctor_fails_closed_and_gives_manual_remediation() -> None:
    doctor = EnvironmentDoctor(which=lambda name: None)

    report = doctor.inspect()

    assert not report.ready
    assert {check.name for check in report.checks} == {"Homebrew", "Colima", "Docker CLI"}
    assert all(check.remediation is not None for check in report.checks)
