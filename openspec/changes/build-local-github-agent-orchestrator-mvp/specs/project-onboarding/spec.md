## ADDED Requirements

### Requirement: Repository registration is explicit
The system SHALL register only repositories explicitly selected by the operator and SHALL store a stable repository identifier, local path, GitHub identity, default branch, and onboarding status.

#### Scenario: Register Zipp as the pilot
- **WHEN** the operator runs onboarding for the Zipp repository
- **THEN** the system records Zipp as a pending project without making it eligible for goal execution

#### Scenario: Reject an unrecognized repository
- **WHEN** a goal references a repository that has not been registered
- **THEN** the system refuses execution and reports that onboarding is required

### Requirement: Onboarding produces a versioned project contract
The system SHALL analyze the registered repository and propose a pull request containing a concise `AGENTS.md` map and a typed `.agent/workflow.yaml` contract for setup, validation, review, sandbox, and permission behavior.

#### Scenario: Generate the initial contract
- **WHEN** onboarding analysis completes for a repository without a project contract
- **THEN** the system creates a reviewable branch and pull request containing the proposed contract rather than writing directly to the default branch

### Requirement: Declared commands are validated
The system MUST execute every required setup and validation command in the project sandbox before declaring onboarding successful.

#### Scenario: All required commands work
- **WHEN** every required onboarding command exits successfully in the sandbox
- **THEN** the onboarding report marks the command contract as verified

#### Scenario: A required command fails
- **WHEN** a required setup, test, lint, typecheck, or build command fails during onboarding
- **THEN** the project remains ineligible and the report includes the failing command and evidence

### Requirement: Human approval gates eligibility
The system SHALL NOT process goals for a project until the onboarding pull request has been human-approved and its contract exists on the configured default branch.

#### Scenario: Onboarding PR is awaiting review
- **WHEN** an issue is labeled `agent:ready` before onboarding approval
- **THEN** the system leaves the issue unexecuted and reports the onboarding prerequisite

#### Scenario: Onboarding is approved
- **WHEN** the approved contract is present on the default branch and passes validation
- **THEN** the system marks the project eligible for goal execution

### Requirement: Unsupported environments fail closed
The system MUST NOT silently fall back to unrestricted host execution when the project cannot run in the configured Colima environment.

#### Scenario: Project requires unsupported host capability
- **WHEN** onboarding detects that required behavior cannot run in the Linux sandbox
- **THEN** the system marks the project unsupported for the MVP and identifies the missing sandbox backend
