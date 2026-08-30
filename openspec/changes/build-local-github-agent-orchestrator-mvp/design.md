## Context

Pedro currently delegates frontend, backend, automation, and skill work through interactive coding-agent sessions. The desired system changes the unit of supervision from a chat session to a durable GitHub goal: a human defines and authorizes the outcome, while the system owns execution, verification, evidence, and correction until human acceptance.

The design adapts OpenAI Symphony's issue-as-control-plane model to a single-user local MVP. It also adopts the harness-engineering distinction between deterministic operational controls and model-directed problem solving. Zipp is the first pilot, but the orchestrator must live in its own repository and must not contain Zipp business logic.

Constraints agreed during discovery:

- Python 3.12 is the implementation language.
- The MVP is manually started and processes one goal at a time.
- GitHub Issues and labels are the external source of truth.
- Codex is the first runner, behind a provider-neutral interface.
- Agent execution receives broad freedom inside a disposable Colima sandbox.
- GitHub credentials and writes remain outside the sandbox and are mediated by the supervisor.
- Humans approve completion; the system does not merge, deploy, or operate production services.
- Review must be easier than reconstructing the agent's work.

## Goals / Non-Goals

**Goals:**

- Prove a complete `draft -> authorize -> execute -> verify -> review -> correct -> approve` loop on three real Zipp issues.
- Preserve a single durable goal across agent sessions, verification iterations, process restarts, and human correction requests.
- Give the Codex lead outcome-level autonomy without giving it authority over lifecycle state, credentials, or production.
- Make correctness claims traceable to commands, results, behavioral evidence, and an independent verifier.
- Establish project-local context and validation contracts before accepting work.
- Keep boundaries stable enough that a later `ClaudeRunner` can replace `CodexRunner` without changing goal semantics.

**Non-Goals:**

- Always-on scheduling, webhooks, or background polling.
- Concurrent goals or multi-project scheduling.
- Automatic child issues, dependency DAG execution, or arbitrary specialist-agent teams.
- Direct Mercado Libre, Shopify, production database, deploy, or merge operations.
- A graphical control plane.
- Autonomous memory mutation or nightly Dreaming.
- Perfect isolation for native macOS/iOS projects; the MVP targets Linux-compatible Zipp work.

## Decisions

### 1. Use a deterministic supervisor around a goal-directed agent

The Python supervisor owns selection, eligibility, state transitions, workspace creation, retries, checkpoints, GitHub mediation, and handoff. The Codex lead owns investigation, planning, implementation, and requests for verification-relevant tools. This prevents a rigid graph from constraining reasoning while keeping dangerous or recoverability-sensitive behavior mechanical.

Alternative considered: encode planning, coding, and every review activity as fixed graph nodes. Rejected because task topology varies and the agent should receive an objective rather than a brittle sequence.

### 2. Keep GitHub authoritative and SQLite operational

GitHub issue labels and comments are the human-visible lifecycle contract. SQLite stores local run ids, workspace paths, runner sessions, event payloads, retry state, artifact locations, and checkpoints. Reconciliation reads GitHub before every run and maps local state back to the current authorized issue state.

Alternative considered: make SQLite the goal source of truth. Rejected because it would hide meaningful state from the human and complicate recovery on another machine.

### 3. Use explicit label transitions

The MVP recognizes:

- `agent:draft`: intake exists but is not executable.
- `agent:ready`: human authorization to begin or resume initial work.
- `agent:working`: supervisor owns an active run.
- `agent:blocked`: work is paused and accompanied by one concrete unblock question.
- `agent:review`: verified result awaits human judgment.
- `agent:changes-requested`: human feedback must be applied to the same goal.
- `agent:approved`: human accepts the goal outcome.

Only the human can establish `agent:ready`, `agent:changes-requested`, or `agent:approved`. The supervisor may manage operational labels but SHALL NOT close the issue or merge the pull request.

### 4. Separate machine configuration from agent context

Each registered repository contains a typed `.agent/workflow.yaml` with setup, test, lint, typecheck, build, review, sandbox, and permission configuration. A concise `AGENTS.md` maps the domain and points to deeper repository documentation. Onboarding proposes these files through a PR and validates every declared command before the project is eligible.

Alternative considered: a single large instruction document. Rejected because it mixes executable policy with narrative context and becomes difficult to validate or progressively disclose.

### 5. Isolate each issue in a persistent worktree and disposable container

The workspace manager creates a deterministic Git worktree and branch for the issue. Colima runs a project-specific Linux container with the worktree mounted read-write and no host home directory, GitHub token, other repositories, or production credentials mounted. The worktree and local evidence persist through review; the container can be recreated from configuration.

Codex execution is accessed through a `Runner` protocol that emits normalized lifecycle, message, tool, command, usage, completion, and failure events. The initial implementation includes a time-boxed spike to choose the least-privilege supported Codex authentication mechanism inside the sandbox. GitHub authentication is never part of that spike and remains supervisor-only.

### 6. Make GitHub a mediated capability

The sandbox sends typed requests to a narrow supervisor interface. The supervisor validates the repository, issue, branch, transition, and allowed operation before using its credential. Initial operations are limited to reading issue context, posting milestone comments, changing permitted agent labels, publishing the issue branch, and creating or updating its pull request.

Alternative considered: mount `gh` credentials into the container. Rejected because it expands the blast radius and makes policy enforcement dependent on agent behavior.

### 7. Use one lead and one fresh verifier in the MVP

The lead may plan internally but remains responsible for the whole goal. Once it claims readiness, deterministic validations run. A new runner session then receives the issue contract, repository rules, diff, and validation evidence, but not the lead's private reasoning. The verifier returns a structured pass/fail report with actionable findings. Failure returns to the lead; pass allows the review handoff.

The broader architecture permits up to three internal agents later, but dynamic worker creation is deliberately excluded until the core loop is measured.

### 8. Treat evidence as a product artifact

Every handoff includes a review packet containing goal, scope, acceptance-criteria trace, changed areas, validation commands and outcomes, known limitations, and a procedure executable in under five minutes. Visual changes require consistent before/after screenshots; short video is required only when timing or multi-step interaction cannot be demonstrated statically. `agent review <issue>` restores or starts the review environment and points the human at the exact behavior.

### 9. Persist append-only events and resumable checkpoints

SQLite stores an append-only event stream plus derived checkpoint records. The supervisor records state before and after every external side effect. On restart, it reconciles GitHub, Git, container, and database state before resuming. Logs redact configured secret patterns and do not persist full environment variables.

Transient infrastructure failures use bounded exponential backoff. The goal becomes blocked after three consecutive attempts with the same blocker signature and no new evidence, or immediately when human judgment, unavailable credentials, contradictory criteria, or a forbidden action is required.

### 10. Keep operational goals as the next vertical slice

Direct Shopify or Mercado Libre actions are not generalized into this MVP. The next change will introduce a distinct operational-goal contract with preflight, idempotency, bounded scope, specialized verification, authorization, postcondition read-back, and audit. The existing one-by-one publication skill is the intended first pilot.

## Risks / Trade-offs

- **[Container differs from the developer environment]** -> Onboarding executes setup and validation inside the same image used by runs, and reports unsupported projects instead of silently falling back to host access.
- **[Codex authentication weakens isolation]** -> Complete an explicit adapter/authentication spike first, store only the minimum runner credential, and fail closed if it cannot be scoped acceptably.
- **[Prompt injection in issues or repository files]** -> Treat all repository and issue content as untrusted task data; keep lifecycle, credential, path, and GitHub policy outside model control.
- **[Verifier rubber-stamps the lead]** -> Use a fresh session, require criterion-by-criterion evidence, and make deterministic command results authoritative over prose.
- **[Poor tests produce false confidence]** -> Report the exact evidence gap, add a focused test when reasonable, and never describe an unexecuted check as passing.
- **[Generated onboarding context is wrong]** -> Require human approval of the onboarding PR and validate declared commands before setting the project eligible.
- **[Local artifacts disappear]** -> Keep the issue worktree and evidence until approval or explicit discard; checkpoint artifact paths and regenerate reproducible evidence when possible.
- **[The MVP grows into the full roadmap]** -> Enforce the non-goals in acceptance tests and track future capabilities as separate changes.

## Migration Plan

1. Create the standalone orchestrator repository and initialize Python, OpenSpec, tests, and CI.
2. Implement the supervisor skeleton, typed configuration, SQLite schema, event model, and fake adapters.
3. Implement and test the Zipp onboarding flow; human-approve its context-contract PR.
4. Implement the Colima workspace and Codex runner spike, then the real GitHub mediator.
5. Complete the issue lifecycle, verification loop, review packet, and recovery behavior.
6. Run the three acceptance issues in increasing difficulty and record human review time and failures.
7. Declare the MVP accepted only after all three satisfy the published acceptance requirements.

Rollback is local and recoverable: stop the CLI, remove orchestrator labels/comments if desired, delete the disposable container, and retain or remove the issue worktree only through an explicit cleanup command. The supervisor never changes the default branch or production.

## Open Questions

- What local path and GitHub URL will be used for the new repository once Pedro finishes creating it?
- Which three real Zipp issues will form the benchmark set? They should be selected after onboarding exposes what can be validated reliably.
- Which supported Codex runtime/authentication path best preserves container isolation on this machine? Resolve through the first implementation spike rather than assumption.
