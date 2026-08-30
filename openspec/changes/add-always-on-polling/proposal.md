## Why

The MVP is intentionally started by hand. Continuous polling should be introduced only after recovery and idempotency are proven under real use.

## What Changes

- Add a supervised local daemon with bounded polling and backoff.
- Add health, pause, drain, and clean shutdown behavior.
- Preserve the same human authorization labels and single-goal policy by default.

## Non-Goals

- Multi-project scheduling or unbounded autonomous operation.

