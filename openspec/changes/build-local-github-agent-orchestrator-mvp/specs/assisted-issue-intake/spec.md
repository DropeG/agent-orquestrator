## ADDED Requirements

### Requirement: Intake accepts an informal problem statement
The `agent draft` command SHALL accept a free-form goal description and SHALL not require the operator to provide an implementation plan, architecture, task list, or test plan.

#### Scenario: Operator provides a rough problem
- **WHEN** the operator describes a problem in informal language
- **THEN** intake begins repository-grounded clarification rather than rejecting the request for missing technical detail

### Requirement: Intake grounds questions in the repository
The intake agent SHALL inspect the registered repository and existing documentation before asking questions that can be answered from local project context.

#### Scenario: Repository contains the answer
- **WHEN** a relevant command, constraint, domain term, or architecture decision is documented in the repository
- **THEN** intake uses that information and does not ask the operator to repeat it

### Requirement: Intake asks only material questions
The intake agent SHALL ask one concise question at a time only when the answer can materially change the outcome, scope, invariant, or verification method.

#### Scenario: Missing detail has a conservative default
- **WHEN** a missing detail can be resolved safely from repository convention or a conservative assumption
- **THEN** intake records the assumption and continues without blocking the operator

#### Scenario: Missing detail changes product behavior
- **WHEN** two plausible interpretations produce materially different user outcomes
- **THEN** intake asks the operator one focused clarification question

### Requirement: Draft issues are outcome-first
The generated issue SHALL contain a goal, problem evidence, observable result, context and importance, testable acceptance criteria, constraints and invariants, non-goals, references, and expected delivery evidence.

#### Scenario: Create an executable draft
- **WHEN** intake has enough information to define the outcome
- **THEN** it creates or updates a GitHub issue carrying `agent:draft` and all required outcome-first sections

### Requirement: Drafting never authorizes execution
The system MUST treat generated issue content as a proposal until a human explicitly applies `agent:ready`.

#### Scenario: Intake finishes successfully
- **WHEN** an issue draft is created
- **THEN** no workspace or coding-agent run starts automatically

### Requirement: Intake supports the MVP work categories
The intake contract SHALL support frontend, backend, automation, skill, test, documentation, refactor, and repository-grounded technical research goals that produce Git-reviewable output.

#### Scenario: External production operation is requested
- **WHEN** the requested primary outcome is a live Shopify, Mercado Libre, deployment, messaging, payment, or production-data action
- **THEN** intake marks the goal unsupported by the development MVP and does not label it ready
