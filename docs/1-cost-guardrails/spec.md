# Feature Spec: Cost Guardrails CI/CD

**Feature ID**: 1-cost-guardrails
**Status**: Ready for implementation
**Version**: 1.0
**Scope**: v1 — cost guardrails only (governance policies are v2)

---

## Overview

Enable automated cost governance for a Databricks data product by integrating cost
guardrails into the GitHub Actions CI/CD pipeline. When a Databricks engineer opens a
pull request that modifies the data product's asset bundle, the pipeline automatically
evaluates whether the proposed infrastructure changes respect the defined cost thresholds.
Violations block the PR or post a warning, depending on the configured action.

---

## Problem Statement

Databricks engineers currently have no visibility into the cost impact of infrastructure
changes until after deployment. There is no automated enforcement of cost policies at
the PR level. Budget overruns are discovered after the fact, not prevented proactively.

---

## User Stories

### US-1 — Cost guardrails check on PR
**As a** Databricks engineer,
**I want** a CI check to automatically evaluate whether my PR will breach cost thresholds,
**so that** I am notified before merging and can adjust my changes accordingly.

**Acceptance criteria:**
- When I open or update a PR targeting `main`, a GitHub Actions check runs automatically
- The check computes the cost delta introduced by my bundle changes
- If any `block` threshold is breached, the check fails and the PR cannot be merged
- If only `warn` thresholds are breached, the check passes but posts a warning comment
- The PR comment shows: cost before, cost after, delta, and which thresholds were triggered
- If no cost change is detected, the check passes silently

---

### US-2 — Define cost thresholds per data product
**As a** data platform engineer,
**I want** to define cost guardrail thresholds in a config file inside the data product repo,
**so that** each data product has its own budget policy that is versioned alongside the code.

**Acceptance criteria:**
- A `.dbcost/guardrails.yml` file at the repo root defines thresholds
- Supported threshold types: `budget_ceiling`, `percentage`, `absolute`
- Each threshold has an `action`: `block` or `warn`
- The config is validated on load; invalid YAML or missing required fields raise a clear error
- Multiple thresholds can be combined (e.g., both a percentage and a budget ceiling)

---

### US-3 — Track cost baseline after deployment
**As a** data platform engineer,
**I want** the data product's deployed cost to be recorded automatically after each successful
production deployment,
**so that** future PRs can compare against an accurate, up-to-date baseline.

**Acceptance criteria:**
- After a successful `databricks bundle deploy --target prod`, a `dbcost state update`
  command runs and writes/updates `dbcost_state.json` in the repo root
- The state file is committed to `main` automatically by the CI pipeline
- If the deployment fails, `dbcost state update` does not run and the state file is unchanged
- The state file records: version, last_updated timestamp, target, tier,
  total_monthly_cost, and per-resource cost breakdown (jobs, pipelines, warehouses)

---

### US-4 — First-time setup with no existing state
**As a** Databricks engineer setting up guardrails for the first time,
**I want** the cost check to still work before the first production deployment,
**so that** guardrails are enforceable from day one even without a baseline.

**Acceptance criteria:**
- If `dbcost_state.json` does not exist, `dbcost guard cost` skips the `budget_ceiling`
  check (no baseline to compare against) but still evaluates `percentage` and `absolute`
  thresholds using the diff output
- A notice is posted to the PR indicating that the budget ceiling check was skipped
  because no state file was found
- `percentage` thresholds are also skipped when `cost_before` is 0 for a resource
  (brand-new resource, no deployed baseline)

---

### US-5 — Non-interactive CI execution
**As a** CI pipeline,
**I want** `dbcost guard cost` to run without any interactive prompts,
**so that** the pipeline does not hang waiting for terminal input.

**Acceptance criteria:**
- `dbcost guard cost` never prompts for user input
- Duration estimates fall back to the `DurationCache` first, then `--default-duration`
- All output goes to stdout/stderr; the command exits 0 (pass) or 1 (fail/block)
- A `--output json` flag produces a machine-readable JSON result alongside human output

---

### US-6 — Production deployment workflow
**As a** Databricks engineer,
**I want** merging to `main` to automatically deploy my bundle to production and update
the cost baseline,
**so that** the deployment and state tracking happen consistently without manual steps.

**Acceptance criteria:**
- Merging a PR to `main` triggers the production deployment workflow
- The workflow runs: `databricks bundle deploy --target prod`
- If deployment succeeds, it runs `dbcost state update` and commits the updated
  `dbcost_state.json` with a `[skip ci]` commit message to avoid re-triggering the pipeline
- If deployment fails, the workflow stops and `dbcost_state.json` is not modified

---

## Functional Requirements

### FR-1: `dbcost guard cost` command

| # | Requirement |
|---|---|
| 1.1 | Command accepts `--bundle` (path to `databricks.yml`), `--target` (default: `prod`), `--tier` (default: `premium`), `--default-duration` (default: `30`), `--output` (default: `table`, option: `json`) |
| 1.2 | Runs the full diff pipeline: `refresh_bundle_plan` → `load_tf_plan_json` → `extract_cluster_changes` → `build_cost_diff` |
| 1.3 | Never calls interactive prompt functions; passes `prompt_fn=None` to `build_resource_hours_map` |
| 1.4 | Loads guardrails from `.dbcost/guardrails.yml` (path configurable via `--guardrails`) |
| 1.5 | Loads cost baseline from `dbcost_state.json` if present; proceeds without it if absent |
| 1.6 | Evaluates all thresholds; collects all violations before deciding exit code |
| 1.7 | Exits 0 if no `block` violations; exits 1 if any `block` violation |
| 1.8 | Prints a Rich table summary (default) or JSON object (`--output json`) |
| 1.9 | Posts guardrail results to PR as a comment when running in GitHub Actions environment (detected via `GITHUB_ACTIONS` env var) |

### FR-2: Threshold evaluation logic

| # | Requirement |
|---|---|
| 2.1 | `budget_ceiling`: `(state_total + delta) > value` → trigger. Skip if no state file. |
| 2.2 | `percentage`: `(delta / cost_before_total) * 100 > value` → trigger. Skip if `cost_before_total == 0`. |
| 2.3 | `absolute`: `delta > value` → trigger. Always evaluated when delta is computable. |
| 2.4 | Each threshold records: name, type, value, actual value computed, triggered (bool), action |
| 2.5 | Warn thresholds do not affect exit code; block thresholds set exit code to 1 |

### FR-3: `dbcost state update` command

| # | Requirement |
|---|---|
| 3.1 | Command accepts `--bundle`, `--target` (default: `prod`), `--tier` (default: `premium`), `--default-duration` |
| 3.2 | Runs full breakdown: `read_bundle` → `calculate_breakdown` in non-interactive mode |
| 3.3 | Writes or overwrites `dbcost_state.json` at the bundle root |
| 3.4 | State file schema: `version`, `last_updated` (ISO 8601), `target`, `tier`, `total_monthly_cost`, `resources.jobs.<name>.monthly_cost`, `resources.pipelines.<name>.monthly_cost`, `resources.warehouses.<name>.monthly_cost` |
| 3.5 | Exits 0 on success, 1 on error |

### FR-4: Guardrails config schema (`.dbcost/guardrails.yml`)

| # | Requirement |
|---|---|
| 4.1 | Top-level key `version` (string, required) |
| 4.2 | Top-level key `cost.currency` (string, default: `EUR`) |
| 4.3 | Top-level key `cost.thresholds` (list, required, min 1 item) |
| 4.4 | Each threshold: `name` (string, required), `type` (enum: `budget_ceiling`/`percentage`/`absolute`, required), `value` (float, required, >0), `action` (enum: `block`/`warn`, required) |
| 4.5 | Missing or malformed file raises `GuardrailsConfigError` with a descriptive message |
| 4.6 | `governance` section is reserved (parsed but ignored in v1) |

### FR-5: GitHub Actions workflows

| # | Requirement |
|---|---|
| 5.1 | `pr-cost-check.yml`: triggers on `pull_request` (types: `opened`, `synchronize`) targeting `main` |
| 5.2 | PR workflow steps: checkout → setup Databricks CLI → install dbcost → run `dbcost guard cost` |
| 5.3 | `deploy-prod.yml`: triggers on `push` to `main` |
| 5.4 | Deploy workflow jobs: `deploy` (runs `databricks bundle deploy --target prod`) → `update-state` (runs only if `deploy` succeeded, via `needs: [deploy]`) |
| 5.5 | `update-state` job commits `dbcost_state.json` with message `chore: update dbcost state [skip ci]` |
| 5.6 | Both workflows authenticate via `DATABRICKS_TOKEN: ${{ secrets.SP_TOKEN }}` and `DATABRICKS_HOST: ${{ vars.DATABRICKS_HOST }}` |

---

## Out of Scope (v1)

- Governance policy checks (`dbcost guard gov`)
- Notification channels (Slack, email, Teams) — v2
- Per-resource threshold rules — v1 only supports aggregate PR-level thresholds
- Multi-target support — v1 focuses on `prod` only
- Dashboard or historical cost tracking UI

---

## Assumptions

- The data product repo contains a single `databricks.yml` at the root
- Terraform state is accessible from the CI runner (same workspace auth)
- `dbcost_durations.json` (duration cache) is committed to the repo alongside `databricks.yml`
- CI runners are `ubuntu-latest`
- The Databricks CLI and Terraform are available in the CI environment via `setup-cli` action and standard Ubuntu apt packages

---

## Dependencies

- Existing `dbcost diff` pipeline (`plan_runner`, `plan_parser`, `diff_engine`) — must remain stable
- Existing `dbcost breakdown` + `cost_engine` — used by `state update`
- Databricks service principal with permissions to run `bundle plan` and `bundle deploy` on the prod workspace
- GitHub repository secrets: `SP_TOKEN`, repository variable: `DATABRICKS_HOST`
