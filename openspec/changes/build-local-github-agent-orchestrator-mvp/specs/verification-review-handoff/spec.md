## ADDED Requirements

### Requirement: Deterministic validation precedes model review
The system SHALL execute the relevant setup, targeted tests, lint, typecheck, build, and smoke commands declared by the project contract before asking the independent verifier for judgment.

#### Scenario: Required validation fails
- **WHEN** any required deterministic check fails
- **THEN** the system returns the command, exit status, and bounded output to the lead for correction and does not create a review handoff

#### Scenario: A check cannot be executed
- **WHEN** a relevant check is unavailable or impossible in the sandbox
- **THEN** the evidence records the gap and reason instead of representing the check as passed

### Requirement: Verification uses a fresh runner session
The verifier SHALL run in a session separate from the lead and SHALL receive the issue contract, repository rules, current diff, and collected evidence needed to assess the result.

#### Scenario: Lead claims completion
- **WHEN** deterministic checks pass
- **THEN** the supervisor starts a fresh verifier session rather than asking the lead to approve its own work

### Requirement: The verifier evaluates every acceptance criterion
The verifier MUST return a structured result that maps each acceptance criterion to evidence and returns either pass or actionable failure findings.

#### Scenario: Criterion lacks evidence
- **WHEN** no executed check, behavioral artifact, or defensible inspection supports a criterion
- **THEN** the verifier fails that criterion and requests the smallest evidence-producing correction

#### Scenario: All criteria are supported
- **WHEN** every criterion is satisfied and no material regression or invariant violation is found
- **THEN** the verifier returns pass with the supporting evidence map

### Requirement: Failed verification re-enters implementation
The system SHALL return verifier findings to the lead and repeat deterministic validation and independent verification after changes.

#### Scenario: Verifier finds a regression
- **WHEN** the verifier returns one or more material findings
- **THEN** the goal remains working and the lead receives the findings as correction requirements

### Requirement: Review packets make human testing fast
Before transitioning to `agent:review`, the system SHALL create or update a pull request with a review packet containing the goal, scope, changed areas, criterion-evidence trace, exact commands and outcomes, limitations, and a human procedure designed to take less than five minutes.

#### Scenario: Backend change is ready
- **WHEN** a backend goal passes verification
- **THEN** the packet includes reproducible requests or commands, expected output, relevant logs, and test results

#### Scenario: Skill or automation change is ready
- **WHEN** a skill or automation goal passes verification
- **THEN** the packet includes representative inputs, dry-run or fixture outputs, evaluated edge cases, and the command needed to repeat the evaluation

### Requirement: Visual evidence is proportional to behavior
The system MUST include before-and-after screenshots for user-visible frontend changes and MUST include a short video only when a static image cannot demonstrate the affected timing or interaction.

#### Scenario: Static visual change
- **WHEN** a frontend change affects layout, styling, or a static state
- **THEN** the packet includes comparable screenshots captured with the same route, data, and viewport

#### Scenario: Multi-step interaction change
- **WHEN** correctness depends on interaction sequence, animation, drag-and-drop, or time
- **THEN** the packet includes a short video plus the reproducible interaction steps

### Requirement: Review environment is recoverable
The `agent review <issue>` command SHALL locate the retained goal workspace, restore required sandbox services, and present the exact URL, command, or artifact needed for human review.

#### Scenario: Human starts review
- **WHEN** the operator runs `agent review` for an issue in review
- **THEN** the system prepares the environment and prints the ordered verification steps without changing project state
