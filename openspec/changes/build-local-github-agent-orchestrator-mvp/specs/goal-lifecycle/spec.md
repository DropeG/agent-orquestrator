## ADDED Requirements

### Requirement: Ready is an explicit human authorization boundary
The system SHALL select only issues in an eligible registered repository that carry `agent:ready` and do not carry a terminal or active incompatible state.

#### Scenario: Ready issue is available
- **WHEN** `agent run` finds an eligible `agent:ready` issue and no goal is active
- **THEN** it claims that issue, records the goal, and transitions it to `agent:working`

#### Scenario: Draft issue is available
- **WHEN** `agent run` finds only issues marked `agent:draft`
- **THEN** it exits without starting agent execution

### Requirement: The MVP processes one goal at a time
The supervisor MUST NOT activate a second issue while another goal is working, blocked pending an in-run response, or being resumed for requested changes.

#### Scenario: Another goal is active
- **WHEN** `agent run` is invoked while a goal owns the execution slot
- **THEN** the command reports the active goal and does not claim another issue

### Requirement: Operational lifecycle is deterministic
The supervisor SHALL own and validate all transitions among draft, ready, working, blocked, review, changes-requested, and approved states.

#### Scenario: Agent asks to mark its own work approved
- **WHEN** a runner output requests approval or completion without the human approval label
- **THEN** the supervisor ignores that requested transition and preserves human review state

### Requirement: Requested changes resume the same goal
The system SHALL attach human review feedback to the existing goal, branch, pull request, workspace, and evidence history.

#### Scenario: Human requests corrections
- **WHEN** the human adds feedback and applies `agent:changes-requested`
- **THEN** the next run resumes the existing goal and returns it through verification before review

### Requirement: Human approval completes but does not merge
The system SHALL mark local goal execution complete only after observing `agent:approved`, and SHALL NOT merge the pull request or close the issue automatically.

#### Scenario: Human approves the result
- **WHEN** the issue receives `agent:approved`
- **THEN** the supervisor records completion and releases the active slot while leaving merge and issue closure to the human

### Requirement: Real blockers preserve the goal
The system SHALL use `agent:blocked` only when progress requires human judgment, missing access, resolution of contradictory criteria, permission for a forbidden action, or three consecutive no-progress attempts with the same blocker signature.

#### Scenario: Repeated identical failure
- **WHEN** three consecutive attempts produce the same blocker signature without new evidence or state change
- **THEN** the system pauses the goal, posts the attempted actions and evidence, and asks one concrete unblock question

#### Scenario: Work remains difficult but progresses
- **WHEN** verification continues to fail but each iteration produces new evidence or a materially different fix
- **THEN** the system keeps working within configured time and cost limits instead of declaring a blocker

### Requirement: GitHub actions are mediated and scoped
The supervisor MUST validate every GitHub write against the registered repository, active issue, allowed labels, issue branch, and permitted operation before execution.

#### Scenario: Sandbox requests a permitted PR update
- **WHEN** the active goal requests publication of its own branch and PR update
- **THEN** the supervisor performs the action using its credential and records the result

#### Scenario: Sandbox requests merge or unrelated mutation
- **WHEN** a runner requests merge, branch deletion, issue closure, another-repository access, or an unapproved label transition
- **THEN** the supervisor denies the action and records a policy event without exposing its credential
