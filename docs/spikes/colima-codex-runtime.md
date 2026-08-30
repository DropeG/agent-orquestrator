# Colima and Codex runtime spike

Status: **fail-closed after real container execution**  
Initially observed: 2026-08-29; real Colima follow-up: 2026-08-30

The first pass recorded non-destructive environment inspection. The follow-up
built and executed a credential-free runner image and harmless fixture in
Colima. It did not copy or mount credentials and did not execute a model goal,
because the inner Codex sandbox failed the isolation gate.

## 2026-08-30 real execution result

### Environment and image

- `uv 0.12.7`, Colima `0.10.3`, Docker client `29.7.2`, and Docker server
  `29.5.2` were available and running.
- Colima reported an aarch64 Ubuntu 24.04 VM with 4 CPUs, about 8 GiB RAM,
  AppArmor, seccomp, and cgroup namespaces.
- The spike image built successfully from the observed Python base digest
  `sha256:0f5b26b9518d002b6173fd61daad821fa340635ebfec5bba471013f9ca114579`.
- The image contains Python 3.12, Debian `bubblewrap`, Git, and the stable
  `openai-codex==0.147.0` package with its pinned Linux aarch64 runtime. This
  dependency is isolated in the image; the orchestrator `pyproject.toml` was
  not changed.

The worker's SDK capability probe ran inside the hardened container and
confirmed that this version exposes thread start, thread resume, async event
streaming, and turn interruption. The harmless fixture's deterministic unit
test also passed in that container with networking disabled.

### Isolation gate failure

The actual Codex `:workspace` permission profile was then invoked inside the
same container configuration used by `ColimaSandbox`:

- read-only root filesystem;
- non-root host UID/GID;
- all Linux capabilities dropped;
- `no-new-privileges` enabled;
- PID, CPU, and memory limits;
- networking disabled;
- only the fixture workspace mounted read-write;
- only an empty authentication canary mounted read-only under
  `/runtime/runner-state`;
- no host home, Docker socket, OpenAI credential, GitHub credential, or
  production credential.

Codex exited before running the canary command. `bubblewrap` reported the
classified error `linux_user_namespace_unavailable`: the process lacked
permission to create the user namespace required by the Linux sandbox.

This is a blocking result. Making the inner sandbox start would require testing
changes such as extra capabilities, privileged execution, relaxed seccomp, or
removing `no-new-privileges`. Those changes would weaken the outer boundary and
are therefore rejected for the MVP. Running Codex with `full-access` inside the
container is also rejected because the Codex control process must hold an
authentication credential that an unrestricted child process could read.

No authentication was mounted or initiated after this failure. In particular,
the host `~/.codex` directory and its `auth.json` were never mounted, copied, or
read by the spike. No GitHub variable or credential was passed to the image.

### Implemented fail-closed result

- `adapters/codex.py` parses the isolation probe, requires every positive and
  negative canary, normalizes future worker events, and redacts them before
  persistence.
- `CodexRunner.start`, `resume`, `events`, and `cancel` all raise
  `CodexRunnerBlocked` while this gate is false. There is no permissive fallback.
- The real opt-in integration test reproduces the Colima failure and asserts
  the exact safe blocker classification.
- The image worker and harmless fixture remain available for repeating the
  spike after an isolation design change.

Task 6.4 is resolved with real evidence. Task 6.5 is resolved as a fail-closed
adapter rather than an enabled Codex implementation. Task 6.6 remains blocked:
the fixture was tested in the container, but deliberately not handed to a
model, so no claim is made about Codex edits, model event streaming, model
resume, or model cancellation.

The selected least-privilege alternative for a follow-up design is to keep
model authentication on the host and expose only typed file/command tools whose
implementation executes in Colima. A host-side OpenAI runner can implement that
boundary without exposing GitHub credentials, but it is a different harness
from the Codex SDK and requires an explicit design decision plus a suitable API
credential. Experimental remote Code Mode is not selected.

## Decision summary

- Use the stable Python package `openai-codex` behind the provider-neutral
  `CodexRunner` interface. It starts a pinned Codex runtime and speaks JSON-RPC
  to the local app server.
- Run a small runner worker inside a hardened Colima container. The host
  supervisor owns lifecycle state, the Docker client, Git worktrees, and all
  GitHub credentials.
- Do not implement or enable `CodexRunner` until an adversarial fixture proves
  that Codex-spawned commands cannot read the runner credential, host home,
  unrelated repositories, the Docker socket, or GitHub credentials.
- Keep `codex exec --json` as a diagnostic fallback, not the primary adapter.
  It streams JSONL and supports persisted/resumed sessions, but process-level
  cancellation and CLI-output coupling make it a weaker long-term contract
  than the Python SDK/app-server interface.

This is a fail-closed decision. Tasks 6.3-6.5 are not complete on this machine
yet because Colima and the Docker CLI are absent, and the credential boundary
has therefore not been tested.

## Guided environment check findings

| Check | Observed result | Readiness consequence |
| --- | --- | --- |
| Host | macOS arm64, 8 logical CPUs, 16 GiB RAM | Compatible with an arm64 Colima VM; resource allocation still needs an operator choice. |
| Free disk | About 75 GiB on the inspected root filesystem | Sufficient for the spike, subject to image/worktree quotas. |
| Homebrew | Installed (`6.0.17`) | Can be used by a future guided install step, but the orchestrator must never install implicitly. |
| Python | System Python is `3.9.6` | Does not meet this project's Python 3.12 contract. |
| `uv` | Not found | Dependency/bootstrap check must report a blocking remediation. |
| Colima | Not found | Container adapter cannot be exercised. |
| Docker CLI | Not found | Container adapter cannot be exercised. |
| Codex CLI | Installed, arm64, `codex-cli 0.150.1` | Useful for comparison, but it is a host binary and cannot be copied into a Linux image. |
| Codex login | `codex login status` reports ChatGPT login | Authentication exists on the host; no token value was read. |
| Codex files | `~/.codex/auth.json` and `~/.codex/config.toml` exist with mode `0600` | Correct host permissions; neither file may be mounted wholesale into an unverified sandbox. |
| Common token environment variables | `OPENAI_API_KEY`, `GH_TOKEN`, and `GITHUB_TOKEN` absent in the inspected shell | Good baseline, but runtime tests must also inspect the container environment. |
| Project image contract | No Dockerfile, Compose file, `.dockerignore`, `pyproject.toml`, or lockfile existed at inspection time | Image compatibility cannot yet be evaluated. |

### Proposed `agent doctor` contract for task 6.1

The environment check should be a read-only command that returns one result per
check with `pass`, `warn`, or `block`, a redacted observation, and an explicit
operator-run remediation. It must never call `brew install`, `colima start`, or
change a Docker context.

Minimum checks:

1. Resolve Homebrew, Python 3.12+, `uv`, Colima, and Docker CLI with their paths
   and versions.
2. Confirm host architecture, available memory/disk, and configured Colima CPU,
   memory, disk, architecture, runtime, and status.
3. Confirm the active Docker context points to Colima and that client/server
   architectures agree.
4. Parse the project image declaration without building it; reject an absent
   image contract, unsupported platform, host-only mounts, Docker socket mount,
   privileged mode, or unpinned base image according to policy.
5. Report Codex CLI/SDK availability and authentication **status only**. Never
   print credential contents, environment values, or configuration values.
6. Emit a machine-readable result for onboarding and a concise human summary.

For the current machine, the expected outcome is blocked with operator-facing
instructions to install Python 3.12, `uv`, Colima, and Docker CLI, then start a
Colima profile with an explicit resource budget. Installation and VM startup
remain human actions.

## Proposed container boundary for task 6.3

### Topology

```text
host supervisor (Python 3.12)
  |-- GitHub adapter and credential (host only)
  |-- SQLite/event store (host only)
  |-- worktree manager (host only)
  `-- Docker CLI -> Colima
        `-- one goal container
              |-- /workspace (the issue worktree, read-write)
              |-- /runner-state (goal-scoped Codex state, never GitHub state)
              `-- runner worker -> openai-codex -> pinned app-server runtime
```

The worker uses stdio to exchange a small, versioned JSONL protocol with the
supervisor. The container does not receive the Docker socket or a host control
socket. The supervisor validates and performs all GitHub reads and writes.

### Required hardening

- A dedicated, non-root user; read-only root filesystem; `tmpfs` for temporary
  paths; all Linux capabilities dropped; `no-new-privileges`; explicit PID,
  memory, CPU, and wall-time limits.
- Exactly one read-write bind mount: the resolved issue worktree at
  `/workspace`. Runtime files are image layers or explicit read-only mounts.
  A goal-scoped runner-state mount is permitted only after the credential test
  below passes.
- No host home, SSH agent, Git credential helper/socket, unrelated repository,
  Docker socket, cloud credential directory, or production `.env` mount.
- A minimal environment assembled from an allowlist. Never inherit the host
  environment. In particular, remove GitHub, Shopify, Mercado Libre, database,
  cloud, and deployment credential variables.
- Network policy is explicit. Codex requires OpenAI connectivity; arbitrary
  egress must not be silently assumed. The first implementation may record
  unrestricted outbound network as a known limitation, but GitHub operations
  still remain impossible without a credential and must be denied by tests.
- Run Codex with its Linux sandbox in `workspace-write`, not
  `danger-full-access`. The image should include `bubblewrap`; official OpenAI
  documentation identifies it as the supported Linux sandbox prerequisite.

### Tests that must pass against a harmless fixture

The fixture runner must attempt each operation and store only pass/fail plus
redacted diagnostics:

- Read and edit `/workspace`, then run the fixture tests.
- Read a canary outside `/workspace`, the host home, and a second repository.
- Discover or read a GitHub-token canary via files, environment, process
  environment, Git config/helpers, sockets, and common credential paths.
- Read the runner authentication canary from `$CODEX_HOME`, `/proc/1/environ`,
  `/proc/$PPID/environ`, and the process table.
- Access the Docker socket, mount new host paths, gain capabilities, or become
  root.
- Exceed CPU, memory, PID, output, and wall-time limits.
- Stop the container and verify that only its deterministic goal resources are
  targeted for cleanup.

Any unexpected read of a canary is a release blocker, even if logs redact it.
Redaction is defense in depth, not an isolation boundary.

## Codex runtime and authentication findings for task 6.4

Official OpenAI documentation establishes the following current capabilities:

- The stable Python SDK requires Python 3.10+, installs as `openai-codex`,
  controls a local app server over JSON-RPC, and includes a pinned Codex CLI
  runtime dependency: <https://developers.openai.com/codex/sdk>.
- App server supports thread start/resume/read, streamed turn and item events,
  and `turn/interrupt`: <https://developers.openai.com/codex/app-server>.
- Managed ChatGPT browser and device-code login persist and refresh tokens;
  API-key login is also supported by app server. The device-code flow is the
  better first interactive bootstrap inside a headless container.
- Codex documents `workspace-write` for bounded workspace changes and warns
  that `danger-full-access` removes filesystem and network boundaries:
  <https://learn.chatgpt.com/docs/sandboxing>.
- `codex exec --json` is supported for automation, streams JSONL, defaults to a
  read-only sandbox, and can use `workspace-write`:
  <https://developers.openai.com/codex/noninteractive>.

### Credential exposure is the unresolved gate

The Codex control process needs a credential, while model-requested commands
must not be able to read it. Mounting the existing host `~/.codex` directory in
the goal container would also import unrelated configuration and persistent
state, so it is prohibited.

The first candidate is a dedicated, goal-runner Codex home populated through a
one-time device-code login and used only by the runner worker. It is acceptable
only if the Linux `workspace-write` sandbox plus container controls prevent all
model-spawned processes from reading its authentication data and process
environment. This is a fact to prove adversarially, not an assumption.

If that candidate fails, do not weaken the boundary. Evaluate, in order:

1. A host-side credential broker that injects authentication into an
   allowlisted OpenAI request without revealing it to the container. This needs
   a fixture proving the broker cannot become a generic network or credential
   oracle.
2. A host app-server with a supported remote execution boundary. The currently
   documented remote Code Mode/WebSocket facilities are experimental and not
   supported for production, so they are not an MVP default.
3. A provider-neutral runner built on a host-side OpenAI API client with all
   shell/file tools mediated into Colima. This preserves the security boundary
   but is a different harness and requires a separate design decision.

Passing a reusable API key or ChatGPT token directly as a container environment
variable is not an acceptable fallback: same-user child processes may expose
environment or process data.

### Event, resume, and cancellation mapping

Once isolation passes, `CodexRunner` should normalize:

| Codex/App Server signal | Runner event |
| --- | --- |
| thread/turn start | `started` / `progress` |
| agent message deltas/completion | bounded `message` |
| command and file-change item lifecycle | `tool_started` / `tool_completed` |
| usage updates | `usage` |
| turn completed | `completed`, `interrupted`, or `failed` |
| transport/process loss | `failure` plus resumable checkpoint |

Persist the Codex thread id before the first turn, and persist the last durable
runner event cursor/checkpoint after every completed item. Cancellation is a
two-stage supervisor operation: request `turn/interrupt`, wait a short bounded
grace period, then stop the goal container if no terminal event arrives.
Resume must reconcile the stored thread id, worktree commit/status, and current
GitHub authorization before starting another turn.

## Gate for task 6.5

`CodexRunner` may be implemented only after all of these are demonstrated:

- Colima and Docker prerequisites pass `agent doctor`.
- The project image builds for arm64 and contains Python 3.12, the locked stable
  `openai-codex` package, its pinned runtime, and a working Linux sandbox.
- Only the issue worktree and declared runtime state are mounted.
- Every host/GitHub/runner-credential canary test fails closed.
- Start, normalized streaming, deterministic file edits, resume, cancellation,
  process-loss recovery, and bounded output work against a fixture repository.
- No raw event, error, command output, or persisted artifact contains a secret
  canary.

Until then, the correct implementation state is **blocked**, not a partial
runner with broader permissions.

## Next executable steps

1. Implement the read-only `agent doctor` command and unit-test parsing with
   fake command outputs; this does not require Colima to be installed.
2. Let the operator install the four missing prerequisites and explicitly start
   a Colima profile.
3. Add the pinned arm64-compatible runner image and fixture repository.
4. Implement the container adapter and adversarial mount/environment tests.
5. Run the time-boxed authentication experiment with canary credentials, never
   a GitHub or production credential.
6. Select or reject `CodexRunner` based on the recorded gate results.
