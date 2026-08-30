# Zipp onboarding discovery

Read-only discovery performed on 2026-08-29 against `/Users/pedro/Documents/Pegas/zipp` at `main` (`78a4182`). No Zipp file was modified intentionally. The checkout already contained an unrelated local modification to `automations/product-publishing/sync_mappings.json`; an orchestrated worktree must never absorb or overwrite it.

## Recommendation

Zipp is suitable as the first onboarding target after two conditions are met:

1. The sandbox excludes local credentials and runtime state instead of mounting the host checkout wholesale.
2. Required validation targets only the hermetic stock-sync unit suite. The files named `test_*` under product publishing are live API probes, not hermetic tests, and must not be included in a blanket `pytest` command.

The onboarding PR should add a root `AGENTS.md` and `.agent/workflow.yaml`. It should not copy the ignored `.agents/AGENTS.md` verbatim: that file is narrow, partly workspace-global, and contains provider/model advice that is not repository architecture.

## Repository map

- `automations/stock-sync/`: the only automation presented as active. It receives Shopify and Mercado Libre webhooks, persists a SQLite queue, performs a dry-run phase, and can apply real stock mutations.
- `automations/product-publishing/`: Shopify-to-Mercado-Libre publishing tools. `sync_mappings.json` is tracked operational state used to prevent duplicate publication.
- `automations/inventory-reports/`: report generation and optional real Shopify stock updates from spreadsheets.
- `automations/inactive-listings/`: documentation/history only; no implementation currently present.
- `shared/`: repository-wide Shopify, Mercado Libre, Gemini, and path helpers.
- `data/`: ignored runtime SQLite and webhook payload state; only `.gitkeep` is tracked.
- `docs/`: repository-wide structure, documentation protocol, and server baseline.
- `openspec/`: specifications and change history. One active change exists: `sync-meli-sales-to-shopify-stock`.

The key domain vocabulary is: Shopify is the source of truth for digital product/stock data; Mercado Libre (Meli) is the marketplace; SQLite is the durable queue/audit log; `dry-run` calculates and records an intended stock transition; `apply` performs a real external mutation; `sync_mappings.json` prevents duplicate product publication.

## Toolchain and verified commands

Observed requirements:

- Python 3.11 or newer is documented. The checked-in `requirements.txt` is not locked.
- Node.js 22 or newer is required for `node:sqlite` in the webhook catcher.
- No `pyproject.toml`, package manifest, formatter, linter, type checker, build command, Dockerfile, Compose file, or CI workflow exists.
- The host has Python 3.11 in `venv`, Node 22.23.1, `cloudflared`, Git, GitHub CLI, and SQLite. It does **not** currently have `colima` or `docker` on `PATH`.

Safe checks run during discovery:

```bash
./venv/bin/python -m unittest automations.stock-sync.tests.test_meli_to_shopify_stock
# 10 tests passed

./venv/bin/python -m compileall -q shared automations
# passed

node --check automations/stock-sync/scripts/shopify_webhook_catcher.js
# passed
```

Recommended deterministic gates from the repository root:

```bash
./venv/bin/python -m unittest automations.stock-sync.tests.test_meli_to_shopify_stock
./venv/bin/python -m compileall -q shared automations
node --check automations/stock-sync/scripts/shopify_webhook_catcher.js
git diff --check
```

There is currently no honest lint, typecheck, or build gate. The onboarding contract should record those capabilities as unavailable rather than inventing a passing placeholder.

Setup in a fresh Linux container can use:

```bash
python3 -m venv venv
./venv/bin/python -m pip install -r requirements.txt
```

The base image must also provide Node 22. Dependency installation requires temporary outbound access to the Python package index; normal validation should run without network.

## Unsafe or non-hermetic commands

Do not execute these automatically during implementation or verification:

- `pytest` or test auto-discovery across the whole repository. `automations/product-publishing/tests/test_sync_one.py` reads Shopify and POSTs to Mercado Libre's validation endpoint; `test_ai_sync.py` also calls Shopify, Gemini, and Mercado Libre.
- Any command containing `--apply` or `--publish`. These mutate real Shopify or Mercado Libre data.
- The stock-sync processors even without `--apply` unless a goal explicitly authorizes an integration exercise. Their dry-run mode calls live APIs, writes `data/stock_sync.db`, and may refresh and rewrite `meli_tokens.json`.
- `shared/meli_client.py`, which starts an interactive OAuth flow and writes `meli_tokens.json`.
- The webhook catcher as a routine check. It opens a port and writes SQLite state. Use `node --check` for deterministic validation.
- Inventory scripts against real spreadsheets; one script has a developer-specific default path under `/Users/pedro/Downloads`.

## Secrets, state, and workspace isolation

The host checkout contains `.env`, multiple `meli_tokens*.json` files, generated product exports, runtime webhook data, temporary image directories, two large Python virtual environments, and a modified tracked `sync_mappings.json`. These are concrete reasons not to mount the host repository directory into the agent container.

The supervisor should create a clean Git worktree and mount only that issue worktree. It must not mount:

- the source checkout;
- the user's home directory or SSH configuration;
- `.env` or `.env.*` except the tracked `.env.example`;
- `meli_tokens*.json`;
- `data/**` runtime contents;
- ignored exports, audits, logs, temporary images, or host virtual environments;
- GitHub credentials.

The sandbox should allow writes to tracked source/docs plus ignored build/test artifacts in the issue worktree, but treat `.git/**`, live credentials, runtime databases, and external commerce mutations as supervisor-denied. `automations/product-publishing/sync_mappings.json` should be deny-by-default because it is operational idempotency state; a narrowly scoped issue can request a human-approved exception.

## Colima compatibility

No repository container definition exists, so compatibility is not yet proven. The code is otherwise likely portable to an ARM64 Linux container: Python paths are derived from the repository root, and Node uses built-in `node:sqlite`. The pilot image needs Python 3.11+ and Node 22+ for `linux/arm64` (and preferably `linux/amd64`).

Network-facing local testing needs port 3000 and optionally a Cloudflare tunnel, but neither is required for the default deterministic gates. Live API/tunnel tests should be a separate human-authorized evidence profile, not part of ordinary agent validation.

Before accepting Zipp onboarding, install/verify Colima and Docker externally, build the chosen image, run the four deterministic gates in a clean worktree with no secret mounts, and confirm attempts to read host credential paths fail.

## Proposed `.agent/workflow.yaml`

This is a semantic candidate for the v1 schema; adapt key spelling to the implemented schema without weakening the rules.

```yaml
version: 1
project:
  id: zipp
  repository: DropeG/zipp
  default_branch: main

runtime:
  image: agent-orchestrator/python-node:py3.12-node22
  working_directory: /workspace
  architecture: [linux/arm64, linux/amd64]

setup:
  commands:
    - python3 -m venv venv
    - ./venv/bin/python -m pip install -r requirements.txt
  network: package-install-only
  timeout_seconds: 600

checks:
  required:
    - id: stock-sync-unit
      command: ./venv/bin/python -m unittest automations.stock-sync.tests.test_meli_to_shopify_stock
      timeout_seconds: 120
      network: false
    - id: python-compile
      command: ./venv/bin/python -m compileall -q shared automations
      timeout_seconds: 60
      network: false
    - id: webhook-js-syntax
      command: node --check automations/stock-sync/scripts/shopify_webhook_catcher.js
      timeout_seconds: 30
      network: false
    - id: diff-check
      command: git diff --check
      timeout_seconds: 30
      network: false
  unavailable:
    - lint
    - typecheck
    - build

review:
  default_profile: automation
  commands:
    - ./venv/bin/python -m unittest automations.stock-sync.tests.test_meli_to_shopify_stock
  instructions: >-
    Review the acceptance trace and diff, then reproduce the relevant hermetic command.
    Never use --apply or --publish during review unless the issue and a human explicitly authorize a live operation.

sandbox:
  engine: colima
  mount: issue-worktree-only
  network_default: deny
  ports: []
  resources:
    cpus: 4
    memory_mb: 6144
    disk_mb: 10240

limits:
  wall_time_seconds: 3600
  max_output_bytes_per_command: 1048576
  max_retries_without_progress: 3

permissions:
  writable_paths:
    - automations/**
    - shared/**
    - docs/**
    - openspec/**
    - README.md
    - requirements.txt
    - .agent/**
    - AGENTS.md
  denied_paths:
    - .git/**
    - .env
    - .env.*
    - meli_tokens*.json
    - data/**
    - logs/**
    - .tmp_shopify_images*/**
    - automations/product-publishing/sync_mappings.json
  denied_command_patterns:
    - "--apply"
    - "--publish"
  external_writes: deny
  github_credentials: supervisor-only

evidence:
  required:
    - acceptance-trace
    - changed-files
    - command-results
    - limitations
    - human-review-steps
  profiles:
    automation:
      require_logs: true
      require_screenshots: false
      require_video: false
    documentation:
      require_rendered-preview: false
    frontend:
      require_screenshots: true
      require_video_when_interaction_changes: true
```

## Proposed root `AGENTS.md`

The concise root guide should state:

```markdown
# Zipp agent guide

Zipp is a hub of operational automations, not one application. Work inside the automation named by the issue and preserve the repository-level contracts in `shared/`, `docs/`, and `openspec/`.

## Domain map
- `automations/stock-sync/`: active Shopify/Mercado Libre stock synchronization. Shopify is the digital source of truth; SQLite is its queue/audit log; dry-run prepares; apply mutates real stock.
- `automations/product-publishing/`: Shopify-to-Mercado-Libre publication. `sync_mappings.json` is operational idempotency state.
- `automations/inventory-reports/`: report generation and optional Shopify stock updates.
- `shared/`: Shopify, Mercado Libre, Gemini, and repository-path integrations shared by automations.
- `docs/`: global repository and documentation rules.
- `openspec/`: planned and archived changes.

Read the target automation's README and local docs before editing. Follow `docs/AUTOMATION_DOCUMENTATION_PROTOCOL.md` for automation documentation. Do not present incomplete automations as active.

## Safety
Never read, print, copy, commit, or modify `.env`, `meli_tokens*.json`, runtime databases, logs, generated exports, or temporary image workspaces. Never run commands with `--apply` or `--publish` without explicit human authorization for that exact operation. A stock-sync dry-run still contacts live services and writes runtime state, so it is not a default test. Do not run blanket product-publishing test discovery: those files contain live API probes.

## Deterministic checks
Run the required commands declared in `.agent/workflow.yaml`. The current hermetic suite is the stock-sync unittest plus Python compilation, Node syntax validation, and `git diff --check`. No repository-wide lint, typecheck, or build gate currently exists; report that honestly.

Keep unrelated local or operational state unchanged. Add new automation code under `automations/<automation-id>/`, reusable integrations under `shared/`, and document real behavior rather than intended behavior.
```

## Onboarding review checklist

- Confirm Colima/Docker installation and image support; neither command is currently available on the host.
- Confirm the generated clean worktree contains no ignored host secrets or runtime files.
- Confirm all four deterministic gates pass inside the container with network disabled after setup.
- Confirm product-publishing live probes are not auto-discovered.
- Confirm `.git`, GitHub credentials, host home, `.env`, Meli tokens, SQLite state, and `sync_mappings.json` cannot be mutated by the runner.
- Decide explicitly whether any first pilot issue needs outbound documentation access. No commerce credential should be mounted for the initial three code goals.
- Resolve whether `sync_mappings.json` remains tracked operational state long-term; onboarding should protect it regardless.
