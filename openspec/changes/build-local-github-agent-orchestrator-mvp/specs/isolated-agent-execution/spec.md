## ADDED Requirements

### Requirement: Every goal has a deterministic isolated workspace
The workspace manager SHALL create a dedicated branch, Git worktree, and sandbox identity derived from the registered repository and GitHub issue number.

#### Scenario: Start a new goal
- **WHEN** an eligible issue is claimed for the first time
- **THEN** the system creates a deterministic issue branch and worktree without modifying the operator's primary checkout

#### Scenario: Resume an existing goal
- **WHEN** the same goal is resumed after interruption or requested changes
- **THEN** the system reuses and reconciles its prior branch and worktree rather than creating an unrelated workspace

### Requirement: Agent commands run inside Colima
The system MUST execute project mutation and validation commands inside the configured disposable Colima environment for Linux-compatible MVP projects.

#### Scenario: Lead executes a project command
- **WHEN** Codex requests a shell or project-tool action
- **THEN** the action executes against the mounted issue worktree inside the project sandbox

### Requirement: The sandbox excludes host authority
The sandbox MUST NOT mount the operator's home directory, unrelated repositories, GitHub credential, production credential, or unrestricted host filesystem.

#### Scenario: Goal inspects available files
- **WHEN** the runner enumerates accessible paths
- **THEN** only the project workspace, declared runtime files, and explicitly approved read-only resources are available

### Requirement: The lead receives a goal contract and autonomy
The Codex lead SHALL receive the issue outcome, acceptance criteria, repository contract, allowed capabilities, stopping rules, and available tools, while retaining control over investigation, planning, edits, and iteration strategy.

#### Scenario: Task topology is not known in advance
- **WHEN** a goal requires changes that cannot be predicted from the issue alone
- **THEN** the lead inspects the repository and chooses an implementation path without requiring a preapproved step-by-step plan

### Requirement: Runner integration is provider-neutral
The supervisor SHALL interact with Codex through a runner protocol with normalized start, event, resume, cancel, result, and failure semantics.

#### Scenario: Codex emits runtime events
- **WHEN** the Codex adapter receives messages, tool activity, command results, completion, or failure
- **THEN** it converts them into the common event model before the supervisor persists or acts on them

### Requirement: Runtime limits are enforced outside the model
The supervisor MUST enforce configured wall-time, resource, retry, and cancellation limits independently of runner compliance.

#### Scenario: Runtime budget is exhausted
- **WHEN** an active run reaches its configured limit
- **THEN** the supervisor checkpoints state, terminates the run safely, and reports the limit without falsely marking the goal complete

### Requirement: Cleanup is explicit and recoverable
The system SHALL retain the issue worktree and review evidence until human approval or an explicit discard command, and SHALL require an explicit cleanup target.

#### Scenario: Goal enters human review
- **WHEN** verification passes and the PR is ready
- **THEN** the worktree remains available for `agent review`

#### Scenario: Operator discards a goal
- **WHEN** the operator explicitly requests cleanup for a resolved issue identifier
- **THEN** the system removes only that goal's disposable resources and reports what was retained or deleted
