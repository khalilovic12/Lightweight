# dbcost

A shift-left FinOps CLI tool for Azure Databricks that helps estimate and control costs for Databricks Asset Bundles.

## Overview

dbcost is a cost estimation and governance tool designed to help data teams understand and control their Azure Databricks spending before deploying workloads. It analyzes Databricks Asset Bundle configurations and provides detailed cost breakdowns based on Azure pricing.

## Features

### Current Features
- **Cost Estimation**: Calculate monthly costs for Databricks workloads defined in `databricks.yml`
- **Detailed Breakdown**: View cost breakdowns by resource type (Jobs, Pipelines, Warehouses)
- **Cost Diff**: Compare monthly costs between current and planned Terraform states
- **Runtime Calculation**: Automatically calculate runtime hours based on:
  - Continuous workloads (730 hours/month)
  - Triggered workloads (parsed from Quartz cron expressions and periodic triggers)
- **Azure Pricing**: Accurate pricing based on:
  - VM instance types and sizes
  - DBU (Databricks Unit) rates
  - Workload tiers (Standard, Premium)
  - DLT editions (Core, Pro, Advanced)
  - Regional pricing
  - Spot/on-demand pricing models

### Planned Features
- **CI/CD Gates**: Validate asset bundles against FinOps, governance, and tagging policies
- **Cost Guardrails**: Monitor pull requests and trigger actions when cost thresholds are exceeded
- **Budget Alerts**: Email notifications when budgets are at risk

## Installation

### Prerequisites
- Python >= 3.9
- pip

### Install from source
```bash
# Clone the repository
git clone <repository-url>
cd dbcost

# Install in editable mode for development
pip install -e .

# Or install with dev dependencies
pip install -e ".[dev]"
```

## Usage

### Estimate runtime
Estimate monthly runtime hours for each workload (no cost calculation):
```bash
dbcost estimate --bundle databricks.yml
dbcost estimate --bundle databricks.yml --default-duration 45
dbcost estimate --bundle databricks.yml --resource daily_etl
```

### Cost Breakdown
Calculate monthly cost breakdown for all resources:
```bash
dbcost breakdown --bundle databricks.yml
dbcost breakdown --bundle databricks.yml --tier standard
dbcost breakdown --bundle databricks.yml --safety-factor 1.5
```

### Cost Diff
Show cost delta between the deployed state and pending bundle changes:
```bash
dbcost diff --bundle databricks.yml
dbcost diff --bundle databricks.yml --target prod
dbcost diff --bundle databricks.yml --monthly-hours 200
```

## Configuration

### Databricks Asset Bundle Format
dbcost reads standard Databricks Asset Bundle YAML files (`databricks.yml`) with support for:
- Jobs (with job clusters and compute configurations)
- Delta Live Tables Pipelines
- SQL Warehouses
- Quartz cron expressions for scheduling

Example:
```yaml
resources:
  jobs:
    my_job:
      name: "ETL Job"
      schedule:
        quartz_cron_expression: "0 0 2 * * ?"
      tasks:
        - task_key: "process_data"
          new_cluster:
            node_type_id: "Standard_DS3_v2"
            num_workers: 2
```

## Architecture

The package is organized into four layers, with a strict dependency direction:
`cli` → `services` → `ingestion` → `domain`

```
src/dbcost/
├── domain/          # Core types — no I/O, no business logic
│   ├── models.py    # Pydantic models (Job, Pipeline, ClusterConfig, BundleResources, …)
│   ├── enums.py     # Shared enumerations (Tier, DLTEdition, SchedulingMode)
│   └── exceptions.py# Custom exception hierarchy
│
├── ingestion/       # Reading and parsing external data
│   ├── bundle_reader.py    # Load + parse databricks.yml → BundleResources
│   ├── schedule_parser.py  # Quartz cron + periodic trigger → monthly run count
│   │                       #   estimate_monthly_runs_cron(cron_expr) → int
│   │                       #   estimate_monthly_runs_from_trigger_type(trigger_dict) → int
│   │                       #   CronParser, PeriodicParser
│   ├── plan_parser.py      # Terraform plan JSON → ClusterChange / ResourceChange
│   └── plan_runner.py      # Subprocess: databricks bundle plan + terraform show -json
│
├── services/        # Pure business logic
│   ├── pricing.py       # Azure VM + DBU pricing (loaded from pricing_data.json)
│   ├── runtime.py       # Monthly runtime hours (continuous / triggered)
│   │                    #   RuntimeCalculator, RuntimeEstimation
│   │                    #   estimate_monthly_runs_periodic(interval, unit) → int
│   ├── cost_engine.py   # Per-task cost breakdown for breakdown command
│   ├── diff_engine.py   # Cost delta computation for diff command
│   └── duration_cache.py# JSON-backed per-task duration cache (dbcost_durations.json)
│
└── cli/             # User-facing layer — no business logic
    ├── commands.py  # Click commands (estimate, breakdown, diff) + interactive prompts
    └── renderers.py # Rich table rendering + schedule formatting
```

### Schedule parsing entry points

Databricks supports two triggering models:

| Trigger model | YAML key | Parser function |
|---|---|---|
| Quartz cron schedule | `schedule.quartz_cron_expression` | `estimate_monthly_runs_cron(cron_expr)` |
| Trigger block (cron or periodic) | `trigger.cron` / `trigger.periodic` | `estimate_monthly_runs_from_trigger_type(trigger_dict)` |
| Periodic (raw interval + unit) | already-parsed values | `estimate_monthly_runs_periodic(interval, unit)` |

`RuntimeCalculator.extract_runs_per_month()` is the single method that handles both `schedule` and `trigger` keys from a parsed resource config dict.

### Call chain for `dbcost breakdown`

```
cli/commands.py::breakdown()
  ingestion/bundle_reader::read_bundle()          load YAML → BundleResources
  cli/commands.py::collect_duration_estimates()   interactive prompts per triggered task
  services/duration_cache::DurationCache.save()   persist user-provided durations
  services/cost_engine::calculate_breakdown()
    ├── services/cost_engine::calculate_job_costs()     per enabled task
    │     ├── services/runtime::RuntimeCalculator        schedule → monthly hours
    │     └── services/pricing::PricingService           VM + DBU rates
    └── services/cost_engine::calculate_pipeline_cost()
          ├── services/runtime::RuntimeCalculator
          └── services/pricing::PricingService
  cli/renderers                                   Rich table output
```

### Call chain for `dbcost diff`

```
cli/commands.py::diff()
  ingestion/plan_runner::refresh_bundle_plan()    subprocess: databricks bundle plan
  ingestion/plan_runner::load_tf_plan_json()      subprocess: terraform plan + show -json
  ingestion/plan_parser::extract_cluster_changes() TF JSON → ClusterChange[]
  ingestion/plan_parser::extract_resource_changes() TF JSON → ResourceChange[] (schedule metadata)
  services/diff_engine::build_resource_hours_map()
    ├── services/duration_cache::DurationCache     per-task duration lookup / prompt / save
    └── services/runtime::RuntimeCalculator        schedule → monthly hours
  services/diff_engine::build_cost_diff()
    └── services/pricing::PricingService           VM + DBU rates (before + after)
  cli/renderers::render_diff_table()              Rich diff table output
```

## Development

### Running Tests
```bash
# Run all tests
pytest

# Run specific test module
pytest tests/unit/test_cost.py

# Run with verbose output
pytest -v

# Run with coverage
pytest --cov=dbcost
```

### Project Structure
```
dbcost/
├── src/dbcost/
│   ├── domain/          # Pydantic models, enums, exceptions
│   ├── ingestion/       # Bundle reader, schedule parser, plan parser
│   ├── services/        # Pricing, runtime, cost engine, diff engine
│   └── cli/             # Click commands, Rich renderers
├── tests/
│   ├── unit/            # Unit tests per module
│   └── integration/     # End-to-end tests with fixture bundles
├── docs/                # Documentation and pricing data scripts
└── pyproject.toml       # Project configuration
```

## bundle_config_schema.json — Reading Guide

> **Purpose:** Reference prompt for Claude Code to efficiently navigate `docs/bundle_config_schema.json` without loading the full file into context.
>
> File stats: **542 KB**, **10,436 lines** — never read in full. Always extract targeted subtrees.

---

### Schema Architecture

```
Root
├── type: "object"
├── properties/                          ← 14 top-level config keys
└── $defs/                               ← ~370 named type definitions
    └── github.com.databricks.cli.bundle/
        ├── "config.Resources"           ← top-level resource map
        ├── "config.Bundle"
        ├── "config.Target"
        ├── "config.Workspace"
        ├── ... (other config.* types)
        └── config/                      ← sub-namespace for resource types
            ├── "resources.Job"
            ├── "resources.Pipeline"
            ├── "resources.Cluster"
            └── ... (all resource types)
```

#### Top-level config keys
`artifacts`, `bundle`, `environments`, `experimental`, `include`, `permissions`, `presets`, `resources`, `run_as`, `scripts`, `sync`, `targets`, `variables`, `workspace`

#### Available resource types
`App`, `Cluster`, `Dashboard`, `DatabaseCatalog`, `DatabaseInstance`, `Job`, `Lifecycle`, `MlflowExperiment`, `MlflowModel`, `ModelServingEndpoint`, `Pipeline`, `QualityMonitor`, `RegisteredModel`, `Schema`, `SecretScope`, `SqlWarehouse`, `SyncedDatabaseTable`, `Volume`

---

### Golden Rule: `oneOf` Convention

Every type uses `oneOf` with exactly 2 entries:
- `oneOf[0]` — **real typed object** with `properties` ✅ always use this
- `oneOf[1]` — variable interpolation pattern (`"${var}"`) — no properties

---

### jq Navigation Commands

#### Level 1 — List all resource types (apps, jobs, pipelines…)
```bash
jq '."$defs"."github.com".databricks.cli.bundle."config.Resources".oneOf[0].properties | keys' \
  docs/bundle_config_schema.json
```

#### Level 2 — Inspect a resource type entry (description + $ref)
```bash
# Replace `jobs` with any resource type name from Level 1
jq '."$defs"."github.com".databricks.cli.bundle."config.Resources".oneOf[0].properties.jobs' \
  docs/bundle_config_schema.json
```

#### Level 3 — List properties of a specific resource
```bash
# Replace `Job` with any resource type (Job, Pipeline, Cluster, App…)
jq '."$defs"."github.com".databricks.cli.bundle.config."resources.Job".oneOf[0].properties | keys' \
  docs/bundle_config_schema.json
```

#### Level 4 — Inspect a specific field of a resource
```bash
# Replace `Job` and `tasks` with your target resource and field
jq '."$defs"."github.com".databricks.cli.bundle.config."resources.Job".oneOf[0].properties.tasks' \
  docs/bundle_config_schema.json
```

#### Level 5 — List properties of a top-level config type (bundle, workspace, target…)
```bash
# Replace `config.Workspace` with any config.* type
jq '."$defs"."github.com".databricks.cli.bundle."config.Workspace".oneOf[0].properties | keys' \
  docs/bundle_config_schema.json
```

#### Level 6 — Inspect a specific field of a config type
```bash
jq '."$defs"."github.com".databricks.cli.bundle."config.Workspace".oneOf[0].properties.host' \
  docs/bundle_config_schema.json
```

---

### Path Cheat Sheet

| What you want | jq base path |
|---|---|
| Top-level resource types | `."$defs"."github.com".databricks.cli.bundle."config.Resources".oneOf[0].properties` |
| A resource's fields (Job, Pipeline…) | `."$defs"."github.com".databricks.cli.bundle.config."resources.<Type>".oneOf[0].properties` |
| A config section's fields (Workspace, Bundle…) | `."$defs"."github.com".databricks.cli.bundle."config.<Type>".oneOf[0].properties` |
| Variable types | `."$defs"."github.com".databricks.cli.bundle.config."variable.<Type>".oneOf[0].properties` |

---

### Reading Strategy

1. **Never load the full file.** Use `jq` to extract only the subtree you need.
2. **Start from Level 1** to orient yourself, then drill down level by level.
3. **Follow `$ref` values** — they point to paths within `$defs` using the pattern `#/$defs/<path>`. Convert slashes to dots for jq.
4. **Always use `oneOf[0]`** for real property definitions.
5. **SDK types** (deeply nested Databricks SDK types) live at:
   ```bash
   ."$defs"."github.com"."databricks-sdk-go"...
   ```
   Trace the `$ref` from a resource field to find the exact path.

