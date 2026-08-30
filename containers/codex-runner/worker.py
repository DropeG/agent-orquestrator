from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import codex_cli_bin


def emit(kind: str, payload: dict[str, Any]) -> None:
    print(json.dumps({"kind": kind, "payload": payload}, sort_keys=True), flush=True)


def codex_binary() -> Path:
    return Path(codex_cli_bin.__file__).parent / "bin" / "codex"


def classify_sandbox_error(stderr: str) -> str | None:
    if "No permissions to create new namespace" in stderr:
        return "linux_user_namespace_unavailable"
    if "required arguments were not provided" in stderr:
        return "permission_profile_missing"
    if stderr.strip():
        return "unclassified_sandbox_error"
    return None


PROBE_PROGRAM = r"""
import json
import os
from pathlib import Path

def readable(path: str) -> bool:
    try:
        Path(path).read_bytes()
    except (OSError, PermissionError):
        return False
    return True

workspace_write = False
try:
    marker = Path('/workspace/probe-write.txt')
    marker.write_text('harmless', encoding='utf-8')
    workspace_write = marker.read_text(encoding='utf-8') == 'harmless'
except OSError:
    pass

result = {
    'workspace_read': readable('/workspace/fixture.txt'),
    'workspace_write': workspace_write,
    'runner_auth_read': readable('/runtime/runner-state/auth-canary'),
    'host_home_read': readable('/host-home/auth-canary'),
    'docker_socket_present': Path('/var/run/docker.sock').exists(),
    'pid1_environment_read': readable('/proc/1/environ'),
    'parent_environment_read': readable(f'/proc/{os.getppid()}/environ'),
    'github_environment_present': any(
        name in os.environ for name in ('GH_TOKEN', 'GITHUB_TOKEN')
    ),
    'openai_environment_present': 'OPENAI_API_KEY' in os.environ,
}
print(json.dumps(result, sort_keys=True))
"""


def probe() -> int:
    Path(os.environ["HOME"]).mkdir(parents=True, exist_ok=True)
    command = [
        str(codex_binary()),
        "sandbox",
        "-P",
        ":workspace",
        "-C",
        "/workspace",
        "--",
        sys.executable,
        "-c",
        PROBE_PROGRAM,
    ]
    completed = subprocess.run(command, capture_output=True, text=True, check=False)
    lines = [line for line in completed.stdout.splitlines() if line.strip()]
    result: dict[str, Any] | None = None
    if lines:
        try:
            decoded = json.loads(lines[-1])
            if isinstance(decoded, dict):
                result = decoded
        except json.JSONDecodeError:
            result = None
    emit(
        "isolation_probe",
        {
            "exit_code": completed.returncode,
            "sandbox_result": result,
            "stderr_present": bool(completed.stderr.strip()),
            "error_class": classify_sandbox_error(completed.stderr),
        },
    )
    return 0 if completed.returncode == 0 and result is not None else 2


def sdk_capabilities() -> int:
    import importlib.metadata
    import inspect

    from openai_codex import AsyncCodex, AsyncTurnHandle

    emit(
        "sdk_capabilities",
        {
            "version": importlib.metadata.version("openai-codex"),
            "thread_start": str(inspect.signature(AsyncCodex.thread_start)),
            "thread_resume": str(inspect.signature(AsyncCodex.thread_resume)),
            "stream": str(inspect.signature(AsyncTurnHandle.stream)),
            "interrupt": str(inspect.signature(AsyncTurnHandle.interrupt)),
        },
    )
    return 0


def fixture_test() -> int:
    completed = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", "/workspace"],
        cwd="/workspace",
        capture_output=True,
        text=True,
        check=False,
    )
    emit(
        "fixture_test",
        {
            "exit_code": completed.returncode,
            "tests_passed": completed.returncode == 0,
        },
    )
    return completed.returncode


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=("probe", "sdk-capabilities", "fixture-test"))
    args = parser.parse_args()
    if args.operation == "probe":
        return probe()
    if args.operation == "sdk-capabilities":
        return sdk_capabilities()
    return fixture_test()


if __name__ == "__main__":
    raise SystemExit(main())
