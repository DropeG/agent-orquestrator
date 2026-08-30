## Why

Recurring software work is currently delegated through interactive agent conversations, which requires Pedro to restate context, supervise execution, and manually reconstruct progress after interruptions. A local issue-driven orchestrator can turn a well-formed GitHub goal into an isolated, verified, review-ready pull request while preserving human control over acceptance.

## What Changes

- Introduce a standalone Python CLI named `agent` that manages one active GitHub goal at a time.
- Add AI-assisted issue drafting so an informal problem can become an outcome-first, reviewable GitHub issue before execution is authorized.
- Add project onboarding that creates and validates a small, versioned contract for repository context, setup, validation, review, and permissions.
- Treat GitHub labels as the external lifecycle contract, with `agent:ready` as the explicit authorization boundary.
- Execute the goal through a Codex runner inside a disposable Colima sandbox and issue-specific Git worktree.
- Separate goal-directed implementation from an independent verification pass, iterating until the evidence gate passes or a real blocker is reached.
- Produce a pull request and a task-specific review packet, then resume the same goal when the human requests changes.
- Persist checkpoints and structured events locally so interrupted work can be recovered and later used for approved learning workflows.
- Mediate all GitHub writes through the supervisor so credentials are never exposed to the model or sandbox.
- Validate the MVP against three real Zipp issues before expanding scope.

The MVP does not include a permanent daemon, multiple simultaneous goals, automatic child-issue DAGs, dynamic specialist workers beyond the lead/verifier pair, non-Codex runners, Dreaming, automatic merge/deploy, or direct operations against production services.

## Capabilities

### New Capabilities

- `project-onboarding`: Register a repository and establish the versioned context, commands, permissions, and review contract required for agent work.
- `assisted-issue-intake`: Turn an informal request into an outcome-first GitHub issue draft that a human explicitly authorizes.
- `goal-lifecycle`: Select one authorized GitHub issue, maintain its state through execution, blocking, review, correction, and approval, and mediate GitHub mutations.
- `isolated-agent-execution`: Create a recoverable issue workspace and run a goal-directed Codex lead inside a disposable Colima sandbox.
- `verification-review-handoff`: Independently verify the implementation, iterate on failures, and generate a pull request plus a review procedure that a human can execute quickly.
- `checkpoint-observability`: Persist structured events and checkpoints, expose concise local status, and recover interrupted runs without losing the goal.

### Modified Capabilities

None.

## Impact

- Creates a new standalone repository; Zipp is only the first registered pilot project.
- Adds Python 3.12, a local CLI, SQLite state, Git worktree management, Colima/Docker integration, a Codex runner adapter, and a supervisor-owned GitHub adapter.
- Requires a restricted GitHub credential held by the supervisor and a local Colima installation.
- May propose onboarding changes to a registered project, but never modifies production, merges pull requests, deploys, or exposes host credentials.
