## ADDED Requirements

### Requirement: Goal events are append-only and structured
The system SHALL persist timestamped structured events for lifecycle transitions, runner activity, commands, tool results, Git operations, GitHub operations, verification findings, retries, blockers, and human feedback.

#### Scenario: A command completes
- **WHEN** a runner or validator command exits
- **THEN** the system records its goal id, phase, command identity, exit status, duration, and bounded redacted output reference

### Requirement: Checkpoints surround external effects
The supervisor MUST persist recoverable state before and after every GitHub write, branch publication, pull-request mutation, and other non-idempotent external effect.

#### Scenario: Process stops after publishing a branch
- **WHEN** the process restarts after the remote branch changed but before the success event was recorded
- **THEN** reconciliation detects the existing branch and continues without publishing a duplicate branch or goal

### Requirement: Restart reconciliation is authoritative
On startup, the system SHALL reconcile SQLite state with the current GitHub issue, Git branch, worktree, sandbox, and pull request before choosing a resume action.

#### Scenario: Local state says working but issue requests changes
- **WHEN** startup observes `agent:changes-requested` on the active issue
- **THEN** the reconciled state resumes correction using the existing goal instead of trusting the stale local phase

### Requirement: Local status is concise and actionable
The `agent status` command SHALL display the active goal, repository, lifecycle phase, elapsed time, current runner role, last meaningful progress, retry or blocker state, and review location without requiring raw-log inspection.

#### Scenario: A goal is working
- **WHEN** the operator runs `agent status`
- **THEN** the output identifies what is active and the last observable advancement without posting a GitHub comment

### Requirement: GitHub progress remains low-noise
The system SHALL post GitHub updates only for meaningful lifecycle milestones, a real blocker, and the review handoff unless the operator explicitly enables verbose reporting.

#### Scenario: Internal implementation step completes
- **WHEN** the lead edits a file or runs an intermediate test
- **THEN** the event is visible locally but no issue comment is posted

### Requirement: Secrets are excluded from observability
The system MUST redact configured secret patterns, MUST NOT persist complete environment-variable collections, and MUST bound stored command and tool output.

#### Scenario: Command output contains a known token
- **WHEN** captured output matches a configured credential pattern
- **THEN** the persisted event replaces the value with a redaction marker

### Requirement: MVP evaluation metrics are recorded
For each of the three pilot issues, the system SHALL record completion outcome, run duration, retry count, verification iterations, interruption recovery result, human review time, requested-correction count, and final acceptance.

#### Scenario: Pilot issue is approved
- **WHEN** a benchmark goal receives human approval
- **THEN** its evaluation record is finalized and remains available for the MVP acceptance report
