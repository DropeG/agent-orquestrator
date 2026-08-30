## Why

Codex is the MVP runner, but goal semantics and safety policy must survive migration to Claude Code or another provider.

## What Changes

- Add provider capability discovery and conformance tests.
- Implement at least one additional runner behind normalized events, resume, cancellation, and results.
- Compare correctness, isolation, recovery, latency, and cost on the same fixture goals.

## Non-Goals

- Provider-specific lifecycle or GitHub authority.

