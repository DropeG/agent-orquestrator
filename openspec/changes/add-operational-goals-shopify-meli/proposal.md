## Why

The existing Shopify-to-Mercado-Libre one-by-one skill proves that an agent can perform a real operation, but production mutations require a stronger contract than Git-reviewable development work.

## What Changes

- Introduce an operational-goal type whose authorization explicitly names one product and one destination operation.
- Run read-only preflight for Shopify source truth, existing sync mapping, Mercado Libre eligibility, stock, variants, images, shipping, and policy constraints.
- Require an idempotency key derived from the product and intended operation; no-op when the postcondition already holds.
- Invoke the existing one-by-one skill only after preflight and within the authorized one-product scope.
- Read back Shopify, Mercado Libre, and `sync_mappings.json` postconditions before claiming success.
- Persist redacted audit evidence, partial-effect state, retries, and a recovery procedure.
- Pause for human judgment when publication would overwrite a conflicting listing, expose an unsupported policy state, or require deletion.

## Capabilities

### New Capabilities

- `operational-goal-contract`: Represent explicit authorization, bounded production authority, expiry, and target identity.
- `shopify-meli-one-product-operation`: Safely execute and verify exactly one idempotent publication or synchronization.
- `operational-audit-recovery`: Reconcile partial external effects and provide operator-readable audit evidence.

## Non-Goals

- Batch publication, arbitrary catalog cleanup, automatic deletion, price strategy, or unattended 24/7 scheduling.

## Acceptance Direction

- A dry-run explains the exact intended write without mutating either service.
- A repeated authorized run cannot create a duplicate listing.
- Success requires postcondition read-back from both services and the local mapping.
- A simulated interruption after any external write resumes or blocks safely with one concrete action.
- All credentials remain in specialized connectors; prompts, logs, and artifacts contain no secrets.

