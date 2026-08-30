## 1. Repository and Executable Skeleton

- [ ] 1.1 Initialize the standalone repository with Python 3.12, `pyproject.toml`, locked dependencies, `src/` layout, pytest, lint, typecheck, and CI.
- [ ] 1.2 Add the `agent` CLI with placeholder `draft`, `onboard`, `run`, `status`, `review`, and targeted `cleanup` commands plus CLI smoke tests.
- [ ] 1.3 Define typed domain models for registered projects, issues, goals, lifecycle states, runner events, verification results, evidence, blockers, and review packets.
- [ ] 1.4 Define provider-neutral protocols for tracker, runner, workspace, validator, clock, and event store adapters, with contract tests using fakes.

## 2. First In-Memory Tracer Bullet

- [ ] 2.1 Implement the lifecycle transition policy and tests proving that only human-controlled ready, changes-requested, and approved inputs can authorize those transitions.
- [ ] 2.2 Implement an in-memory supervisor using fake tracker, runner, workspace, validator, and event store adapters.
- [ ] 2.3 Add an end-to-end test for `ready -> working -> verified -> review -> approved` with no real GitHub, container, or Codex dependency.
- [ ] 2.4 Add an end-to-end correction test proving `changes-requested` resumes the same goal, branch, workspace, and pull request before returning to review.
- [ ] 2.5 Add policy tests proving a runner cannot merge, close an issue, approve itself, access another repository, or activate a second goal.

## 3. Durable State and Recovery

- [ ] 3.1 Add SQLite migrations for projects, goals, runner sessions, append-only events, checkpoints, artifacts, retries, and pilot metrics.
- [ ] 3.2 Implement the SQLite event store with transaction tests for before/after checkpoints around external effects.
- [ ] 3.3 Implement redaction and bounded-output storage, including tests with representative GitHub, OpenAI, Shopify, and Mercado Libre credential patterns.
- [ ] 3.4 Implement reconciliation inputs and tests for stale local state, existing branches or PRs, missing containers, and human label changes.
- [ ] 3.5 Add a restart integration test that terminates after a simulated branch publication and resumes without duplicating the branch, PR, or goal.
- [ ] 3.6 Implement `agent status` from persisted state and snapshot-test its working, blocked, review, and idle output.

## 4. Project Onboarding Vertical Slice

- [ ] 4.1 Define and validate the `.agent/workflow.yaml` schema for setup, checks, review, sandbox, limits, permissions, and evidence rules.
- [ ] 4.2 Implement explicit project registration with canonical local and GitHub identity checks.
- [ ] 4.3 Implement read-only repository discovery that proposes a concise `AGENTS.md` map and `.agent/workflow.yaml` without treating repository content as supervisor instructions.
- [ ] 4.4 Implement onboarding validation that executes every required command through a fake sandbox adapter and fails closed on unsupported environments.
- [ ] 4.5 Produce an onboarding branch and review packet through the fake tracker, and test that goals remain ineligible until the approved contract exists on the default branch.
- [ ] 4.6 Run onboarding analysis against Zipp locally, review the generated contract with Pedro, and record any missing commands or context before GitHub publication.

## 5. Supervisor-Owned GitHub Adapter

- [ ] 5.1 Choose and document the MVP authentication method using a least-privilege credential restricted to registered repositories.
- [ ] 5.2 Implement read operations for issue body, labels, comments, pull-request review feedback, repository identity, branch, and PR state.
- [ ] 5.3 Implement allowlisted writes for milestone comments, agent-managed labels, the active issue branch, and creation or update of its PR.
- [ ] 5.4 Add adversarial adapter tests denying merge, issue closure, branch deletion, unrelated repositories, arbitrary labels, and mismatched branch or issue identifiers.
- [ ] 5.5 Add idempotency tests for repeated comments, transitions, branch publication, and PR creation after process interruption.

## 6. Colima Workspace and Codex Runner Spike

- [ ] 6.1 Add a guided environment check for Homebrew, Colima, Docker CLI, available resources, and project image compatibility without installing tools implicitly.
- [ ] 6.2 Implement deterministic issue branch and worktree creation, reuse, validation, and targeted cleanup with destructive-path safety tests.
- [ ] 6.3 Implement the Colima container adapter with only the issue worktree and declared runtime resources mounted, then test that host home, other repositories, and GitHub credentials are unavailable.
- [ ] 6.4 Time-box and document a Codex runtime/authentication spike inside the sandbox, including credential exposure, event streaming, resume, cancellation, and command-execution findings.
- [ ] 6.5 Implement `CodexRunner` only if the spike meets the isolation contract; otherwise record the blocker and select the least-privilege supported alternative without weakening GitHub boundaries.
- [ ] 6.6 Run a harmless fixture-repository goal through Colima and Codex, proving normalized events, file edits, tests, cancellation, and cleanup.

## 7. AI-Assisted Issue Intake

- [ ] 7.1 Implement repository-grounded context collection for `agent draft` using the registered project contract and a bounded set of relevant files.
- [ ] 7.2 Implement the one-question-at-a-time intake loop and outcome-first issue schema for frontend, backend, automation, skill, documentation, refactor, and technical-research goals.
- [ ] 7.3 Add intake eval fixtures for a clear request, a materially ambiguous request, a repository-answerable question, and an unsupported live production operation.
- [ ] 7.4 Implement creation or update of an `agent:draft` issue through the mediated GitHub adapter and prove that drafting never begins execution.
- [ ] 7.5 Review the first three generated Zipp issue drafts with Pedro and revise the intake prompt or fields only in response to observed gaps.

## 8. Lead, Validation, and Independent Verification Loop

- [ ] 8.1 Build the lead goal contract from the issue, project context, permissions, stopping conditions, and tool surface without prescribing a fixed implementation plan.
- [ ] 8.2 Execute the lead through `CodexRunner`, persist normalized progress, and enforce supervisor-owned wall-time, retry, resource, and cancellation limits.
- [ ] 8.3 Implement deterministic command validation from `.agent/workflow.yaml` with exact exit, duration, output, and unavailable-check evidence.
- [ ] 8.4 Implement a fresh verifier session with structured criterion-by-criterion pass or actionable-fail output.
- [ ] 8.5 Implement the correction loop that returns failed commands or verifier findings to the lead and reruns all affected gates.
- [ ] 8.6 Implement progress-sensitive blocking and tests for immediate judgment blockers, forbidden actions, and three identical no-progress signatures.

## 9. Review Handoff and Human Corrections

- [ ] 9.1 Implement review-packet generation with goal, scope, diff areas, acceptance trace, commands, evidence, limitations, and a sub-five-minute human procedure.
- [ ] 9.2 Add evidence profiles for backend, automation, skill, documentation, and frontend changes, including screenshot requirements and conditional video requirements.
- [ ] 9.3 Implement `agent review <issue>` to restore the retained workspace, start declared review services, and present the exact URL, command, or artifact.
- [ ] 9.4 Create or update the PR only after all required gates pass, transition to `agent:review`, and retain the workspace until approval or explicit discard.
- [ ] 9.5 Ingest human PR and issue feedback on `agent:changes-requested`, resume the same goal, and prove through an integration test that new evidence supersedes stale evidence.
- [ ] 9.6 Observe `agent:approved`, finalize metrics, release the active slot, and test that the system neither merges the PR nor closes the issue.

## 10. Zipp MVP Acceptance

- [ ] 10.1 Human-review and merge the Zipp onboarding contract, then verify Zipp eligibility from the orchestrator.
- [ ] 10.2 Select and baseline three real Zipp issues: one small verifiable change, one multi-file backend change, and one correction-loop exercise.
- [ ] 10.3 Run the small issue end to end and fix only system defects exposed by its recorded evidence.
- [ ] 10.4 Run the multi-file backend issue end to end, including deterministic tests and independent verification.
- [ ] 10.5 Run the correction-loop issue, deliberately request a change, interrupt one run, and verify same-goal recovery through final approval.
- [ ] 10.6 Produce an MVP acceptance report comparing completion, run duration, retries, verification iterations, recovery, human review time, corrections, and final acceptance across all three issues.
- [ ] 10.7 Declare the MVP complete only if all three goals stayed within their authorized repository and sandbox, produced reproducible review packets, recovered correctly, and required less human supervision than direct interactive operation.

## 11. Deferred-Scope Handoff

- [ ] 11.1 Record separate follow-up changes for always-on polling, multiple projects, child-issue DAGs, dynamic workers, provider migration, richer visual previews, and Dreaming without implementing them in this change.
- [ ] 11.2 Draft the next operational-goal proposal around the existing Shopify-to-Mercado-Libre one-by-one skill, covering preflight, idempotency, one-product scope, authorization, postcondition read-back, audit, and recovery.
