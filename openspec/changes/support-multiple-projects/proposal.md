## Why

The MVP deliberately serializes one Zipp goal. Supporting more repositories requires explicit fairness, isolation, and per-project authorization rather than merely adding concurrency.

## What Changes

- Add per-project registration, quotas, eligibility, and scheduling policy.
- Preserve repository-scoped credentials and workspaces.
- Add global and per-project execution limits with observable queue decisions.

## Non-Goals

- Dynamic task decomposition or production operations.

