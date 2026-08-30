from __future__ import annotations

import json
import shutil
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass

CommandRunner = Callable[..., subprocess.CompletedProcess[str]]


@dataclass(frozen=True, slots=True)
class EnvironmentCheck:
    name: str
    passed: bool
    detail: str
    remediation: str | None = None


@dataclass(frozen=True, slots=True)
class EnvironmentReport:
    checks: tuple[EnvironmentCheck, ...]

    @property
    def ready(self) -> bool:
        return all(check.passed for check in self.checks)


class EnvironmentDoctor:
    """Read-only checks for the host tools required by the Colima backend."""

    def __init__(
        self,
        *,
        which: Callable[[str], str | None] = shutil.which,
        command_runner: CommandRunner = subprocess.run,
    ) -> None:
        self._which = which
        self._run = command_runner

    def inspect(
        self,
        *,
        required_cpus: int = 1,
        required_memory_mb: int = 512,
        required_images: Sequence[str] = (),
    ) -> EnvironmentReport:
        checks: list[EnvironmentCheck] = []
        checks.append(self._executable_check("Homebrew", "brew", "Install Homebrew manually."))
        colima = self._executable_check("Colima", "colima", "Install Colima manually.")
        docker = self._executable_check("Docker CLI", "docker", "Install the Docker CLI manually.")
        checks.extend((colima, docker))
        if not colima.passed or not docker.passed:
            return EnvironmentReport(tuple(checks))

        status = self._command(("colima", "status", "--json"))
        if status.returncode != 0:
            checks.append(
                EnvironmentCheck(
                    "Colima runtime",
                    False,
                    status.stderr.strip() or "Colima is not running.",
                    "Start it manually with `colima start` and rerun the check.",
                )
            )
            return EnvironmentReport(tuple(checks))

        try:
            payload = json.loads(status.stdout)
            cpus = int(payload["cpu"])
            memory_mb = int(payload["memory"]) // (1024 * 1024)
            runtime = str(payload["runtime"])
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as error:
            checks.append(
                EnvironmentCheck(
                    "Colima runtime",
                    False,
                    f"Could not parse Colima status: {error}",
                    "Upgrade Colima or inspect `colima status --json` manually.",
                )
            )
            return EnvironmentReport(tuple(checks))

        checks.append(
            EnvironmentCheck(
                "Colima runtime",
                runtime == "docker",
                f"runtime={runtime}, cpus={cpus}, memory={memory_mb} MiB",
                None if runtime == "docker" else "Use a Colima profile with the Docker runtime.",
            )
        )
        enough = cpus >= required_cpus and memory_mb >= required_memory_mb
        checks.append(
            EnvironmentCheck(
                "Colima resources",
                enough,
                f"available={cpus} CPU/{memory_mb} MiB; required={required_cpus} CPU/"
                f"{required_memory_mb} MiB",
                None if enough else "Resize and restart Colima manually, then rerun the check.",
            )
        )

        ping = self._command(("docker", "info", "--format", "{{.OSType}}"))
        checks.append(
            EnvironmentCheck(
                "Docker daemon",
                ping.returncode == 0 and ping.stdout.strip() == "linux",
                ping.stdout.strip() or ping.stderr.strip() or "Docker daemon unavailable.",
                None
                if ping.returncode == 0
                else "Confirm Docker is using the running Colima context.",
            )
        )
        for image in required_images:
            inspected = self._command(("docker", "image", "inspect", image))
            checks.append(
                EnvironmentCheck(
                    f"Container image {image}",
                    inspected.returncode == 0,
                    "available locally" if inspected.returncode == 0 else "not available locally",
                    None
                    if inspected.returncode == 0
                    else f"Review and pull `{image}` manually before onboarding.",
                )
            )
        return EnvironmentReport(tuple(checks))

    def _executable_check(self, name: str, executable: str, remediation: str) -> EnvironmentCheck:
        path = self._which(executable)
        return EnvironmentCheck(
            name,
            path is not None,
            path or f"{executable} was not found on PATH",
            None if path is not None else remediation,
        )

    def _command(self, argv: tuple[str, ...]) -> subprocess.CompletedProcess[str]:
        return self._run(
            argv,
            capture_output=True,
            text=True,
            check=False,
            shell=False,
            timeout=10,
        )
