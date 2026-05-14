# finowl CLI — Detailed Workflow Reference

This document traces the complete execution path for each CLI command, from user
input to output. It is intended for contributors extending the codebase and for
anyone debugging unexpected behaviour.

---

## Table of Contents

1. [Shared concepts](#1-shared-concepts)
2. [`finowl breakdown`](#2-finowl-breakdown)
3. [`finowl diff`](#3-finowl-diff)
4. [Schedule parsing reference](#4-schedule-parsing-reference)
5. [Duration cache](#5-duration-cache)

---

## 1. Shared concepts

### 1.1 Layer responsibilities

| Layer | Package | Rule |
|---|---|---|
| Domain | `finowl.domain` | Types only — Pydantic models, enums, exceptions. No I/O. |
| Ingestion | `finowl.ingestion` | Read external data (YAML, TF JSON, subprocess) and convert to domain types. |
| Services | `finowl.services` | Pure business logic — pricing, runtime, cost calc, diff. No I/O. |
| CLI | `finowl.cli` | User interaction — Click commands, Rich output, interactive prompts. |

Dependencies flow strictly downward: `cli → services → ingestion → domain`.

### 1.2 Scheduling modes

Every Databricks workload falls into one of two runtime modes:

| Mode | Trigger | Monthly hours |
|---|---|---|
| `CONTINUOUS` | `continuous: true` in YAML | 730 h (24 h × 30.4 days) |
| `TRIGGERED` | `schedule:` or `trigger:` | `(duration_per_run_min / 60) × runs_per_month × safety_factor` |

The safety factor (default 1.2) adds a 20 % buffer for run overruns.

### 1.3 Pricing inputs

`PricingService` loads `src/finowl/pricing_data.json` at import time.
The JSON contains:
- `instances` — per-VM DBU count + hourly VM prices (spot / pay-as-you-go)
- `dbu_rates` — per-workload-type DBU rates (standard / premium tier)
- `dlt_rates` — per-DLT-edition DBU rates (core / pro / advanced)
- `serverless_sql_sizes` — DBU counts for serverless SQL warehouse sizes
- `sql_classic_sizes` — hourly rates for classic SQL warehouse sizes

Currency: **EUR**. Default region: **France Central**.

---

## 2. `finowl breakdown`

**Purpose**: Compute and display monthly monetary cost per resource/task.
Persists user-provided duration estimates to `finowl_durations.json`.

**Command signature**:
```
finowl breakdown
  --bundle/-b PATH          (default: databricks.yml)
  --default-duration/-d FLOAT  (default: 30 min)
  --safety-factor/-s FLOAT  (default: 1.2)
  --tier/-t [standard|premium]  (default: premium)
```

### Execution flow

```
cli/commands.py::breakdown()
│
├─ 1. ingestion/bundle_reader.py::read_bundle(bundle_path)
│     returns BundleResources
│
├─ 2. PricingService(tier=pricing_tier)
│     Loads pricing_data.json at construction (module-level cache).
│
├─ 3. RuntimeCalculator(safety_factor=safety_factor)
│
├─ 4. cli/commands.py::collect_duration_estimates(resources, calc, default_duration)
│     Interactive prompts for triggered tasks → duration_overrides dict
│
├─ 5. If duration_overrides non-empty:
│     services/duration_cache.py::DurationCache(bundle_root/finowl_durations.json)
│     cache.set(resource_type, resource_name, task_key, duration, source="breakdown")
│     cache.save()
│
└─ 6. services/cost_engine.py::calculate_breakdown(
         resources, calc, pricing_service, default_duration, duration_overrides)
      │
      ├─ Identifies inlined pipeline keys (pipeline_task references inside jobs)
      │   so they are not double-counted in the pipeline section.
      │
      ├─ For each job:
      │   calculate_job_costs(job_name, job, calc, pricing_service, ...)
      │   │
      │   ├─ Detect continuous vs triggered
      │   ├─ Detect serverless (no new_cluster, no job_cluster_key on any task)
      │   ├─ For each enabled task:
      │   │   resolve_task_cluster(task, job.job_clusters)
      │   │   Resolution order:
      │   │     1. task.new_cluster            → inline ClusterConfig
      │   │     2. task.job_cluster_key        → lookup in job.job_clusters[]
      │   │     3. task.existing_cluster_id    → status="existing_cluster"
      │   │     4. task.warehouse_id           → calculate_warehouse_cost()
      │   │     5. task.pipeline_task          → calculate_pipeline_cost()
      │   │
      │   ├─ Runtime hours:
      │   │   duration = duration_overrides.get((type, name, task_key), default_duration)
      │   │   RuntimeCalculator.calculate_from_config(job_dict, duration)
      │   │     → RuntimeEstimation.monthly_hours
      │   │
      │   └─ Pricing:
      │       PricingService.calculate_cluster_cost(
      │         instance_name, num_workers, workload_type="jobs",
      │         photon, monthly_hours, pricing_model, driver_node_type, first_on_demand)
      │       → {"vm_cost", "dbu_cost", "total_cost", ...}
      │
      └─ For each standalone pipeline:
          calculate_pipeline_cost(pipeline_name, pipeline, calc, pricing_service, ...)
          │
          ├─ Detect continuous vs triggered (same as job)
          ├─ Detect serverless (pipeline.serverless or no clusters)
          ├─ resolve_dlt_edition(pipeline) → DLTEdition (core/pro/advanced)
          ├─ detect_photon_pipeline(pipeline, cluster)
          │
          └─ DBU formula (DLT-specific, different from jobs):
              if photon:  dbu_hourly = dbu_count × (num_workers × 2 + 1)
              else:       dbu_hourly = dbu_count × (num_workers + 1)
              dbu_cost = dbu_hourly × dlt_rate × monthly_hours
              vm_cost  = (driver_vm_hourly + worker_vm_hourly) × monthly_hours

      returns BreakdownResult
        .jobs       List[ResourceCost]
        .pipelines  List[ResourceCost]
        .warehouses List[ResourceCost]   (always 730 h/month)
        .total_cost property: sum of all ResourceCost.total_cost

   7. cli/renderers::render_jobs_cost_table()
      cli/renderers::render_pipelines_cost_table()
      cli/renderers::render_cost_summary()
```

### ResourceCost status values

| Status | Meaning |
|---|---|
| `ok` | Cost computed normally |
| `serverless` | Serverless compute — no VM pricing available |
| `existing_cluster` | References an external cluster id — cannot price |
| `pipeline_task` | References a DLT pipeline — priced under the pipeline section |
| `warehouse` | SQL Warehouse task — priced via warehouse DBU rates |
| `disabled` | All tasks are disabled |
| `manual` | No schedule found — runtime is unknown |
| `error` | Instance type or pricing data not found |

### Photon billing model

For jobs compute: Photon doubles the **DBU rate** (not the consumption count).
`PricingService.get_dbu_rate(workload_type, tier, photon=True)` returns `rate × 2`.

For DLT pipelines: Photon doubles the **DBU count** per node:
`dbu_hourly = dbu_count × (num_workers × 2 + 1)`.

### first_on_demand (spot with fallback)

When `azure_attributes.first_on_demand >= 1`, the driver node is always billed
at pay-as-you-go, and the first `first_on_demand - 1` worker nodes are
pay-as-you-go while the remainder are billed at the spot price.

---

## 3. `finowl diff`

**Purpose**: Show the monthly cost delta between the currently deployed Terraform
state and the pending changes described in `databricks.yml`.
Requires the Databricks CLI and the embedded Terraform binary to be present.

**Command signature**:
```
finowl diff
  --bundle/-b PATH          (required)
  --target/-t STRING        (default: dev)
  --tier [standard|premium] (default: premium)
  --default-duration/-d FLOAT  (default: 30 min)
  --monthly-hours/-m FLOAT  (optional: flat override for all resources)
```

### Execution flow

```
cli/commands.py::diff()
│
├─ 1. ingestion/plan_runner.py::refresh_bundle_plan(target, bundle_root)
│     subprocess: databricks bundle plan --target <target>
│     Regenerates .databricks/bundle/<target>/terraform/bundle.tf.json
│     from the current databricks.yml.
│
├─ 2. ingestion/plan_runner.py::load_tf_plan_json(target, bundle_root)
│     subprocess 1: <tf_bin> -chdir=<tf_dir> plan -out=tfplan
│     subprocess 2: <tf_bin> -chdir=<tf_dir> show -json tfplan
│     returns parsed dict (standard terraform plan JSON schema)
│
│     TF binary path: .databricks/bundle/<target>/bin/terraform
│     TF working dir: .databricks/bundle/<target>/terraform/
│
├─ 3. ingestion/plan_parser.py::extract_cluster_changes(tf_plan)
│     Iterates tf_plan["resource_changes"] filtering databricks_job +
│     databricks_pipeline with non-no-op actions.
│     For each job:     _extract_job_cluster_changes()
│       reads job_cluster[] list, builds ClusterConfig for before + after
│     For each pipeline: _extract_pipeline_cluster_changes()
│       reads cluster[] list by index
│     returns List[ClusterChange]
│       .resource_type, .resource_name, .cluster_key, .action
│       .before: Optional[ClusterConfig]    (None for creates)
│       .after:  Optional[ClusterConfig]    (None for deletes)
│
│     Early return: if cluster_changes is empty → "No cluster changes detected"
│
├─ 4. ingestion/plan_parser.py::extract_resource_changes(tf_plan)
│     Same iteration, but produces one ResourceChange per job/pipeline:
│       .is_continuous, .cron_expression, .periodic_interval, .periodic_unit
│       .task_keys, .pipeline_task_keys
│     Scheduling extraction order (jobs):
│       1. continuous[] block present → is_continuous = True
│       2. schedule[].quartz_cron_expression → cron_expression
│       3. trigger[].cron[].quartz_cron_expression → cron_expression
│       4. trigger[].periodic[].interval + unit → periodic_interval/unit
│     returns List[ResourceChange]
│
├─ 5. services/duration_cache.py::DurationCache(bundle_root/finowl_durations.json)
│     Loads existing cached durations from disk (if file exists).
│
├─ 6. services/diff_engine.py::build_resource_hours_map(
│       resource_changes, cache, monthly_hours_override, default_duration, prompt_fn)
│     │
│     │  If --monthly-hours provided: apply flat value to every resource, return early.
│     │
│     │  Otherwise, per ResourceChange:
│     │  ┌─ continuous        → 730.0 h
│     │  ├─ delete action     → look up all cached durations, compute hours for display,
│     │  │                       then remove from cache (cache_dirty = True)
│     │  ├─ no schedule       → 0.0 h (unknown)
│     │  ├─ cron_expression   → _monthly_hours(total_minutes) via
│     │  │                       RuntimeCalculator.calculate_triggered(cron, minutes)
│     │  └─ periodic          → runs_pm via estimate_monthly_runs_periodic(interval, unit)
│     │                          then calculate_triggered_with_runs(runs_pm, minutes)
│     │
│     │  For pipelines: single duration per resource
│     │  For jobs: one duration per task_key; total_minutes = sum of all task durations
│     │
│     │  Cache lookup → prompt (for new creates) → default_duration fallback
│     │  If prompt_fn called: save result to cache (cache_dirty = True)
│     │
│     returns (hours_map, task_durations, cache_dirty)
│       hours_map:      Dict["resource_type:resource_name", float]
│       task_durations: Dict[(rtype, rname, task_key), float]
│
├─ 7. If cache_dirty: DurationCache.save()
│
├─ 8. services/diff_engine.py::build_cost_diff(
│       cluster_changes, pricing_service, pricing_tier, resource_hours=hours_map)
│     │
│     │  For each ClusterChange:
│     │    hours = hours_map.get("resource_type:resource_name", 730.0)
│     │    if before_cluster: compute cost_before
│     │    if after_cluster:  compute cost_after
│     │    delta = cost_after.total_cost - cost_before.total_cost
│     │
│     │  For databricks_job clusters:
│     │    _compute_job_cluster_cost()
│     │    → PricingService.calculate_cluster_cost(workload_type="jobs", ...)
│     │
│     │  For databricks_pipeline clusters:
│     │    _compute_pipeline_cluster_cost()
│     │    → DLT DBU formula + PricingService.get_dlt_rate(edition)
│     │
│     returns List[ClusterCostDiff]
│       .action, .instance_before/after, .workers_before/after
│       .cost_before/after (dicts), .delta, .monthly_hours
│
└─ 9. cli/renderers.py::render_diff_table(
        diffs, target, tier, hours_map, resource_changes, task_durations)
      Rich table: resource | action | instance before→after | monthly hours | cost delta
```

### Terraform plan JSON structure (relevant fields)

```json
{
  "resource_changes": [
    {
      "type": "databricks_job",
      "name": "my_etl_job",
      "change": {
        "actions": ["update"],
        "before": {
          "job_cluster": [{"job_cluster_key": "main", "new_cluster": [{ ...attrs }]}],
          "schedule": [{"quartz_cron_expression": "0 0 2 * * ?"}]
        },
        "after": { ... }
      }
    }
  ]
}
```

Terraform represents nested singleton blocks as single-element lists.
`plan_parser` normalises these with `list[0] if list else None` guards.

### Cache interaction in diff

| Resource action | Cache read | Cache write |
|---|---|---|
| `create` (new triggered resource) | No hit | Prompted duration saved |
| `update` (existing resource) | Hit returns cached duration | Not written (keeps existing) |
| `delete` | Hit used for cost display | Entry removed from cache |
| `continuous` | Not consulted | Not written |

---

## 4. Schedule parsing reference

All schedule parsing is in `ingestion/schedule_parser.py`.

### CronParser

Normalises Quartz cron (6–7 fields) to standard 5-field form, then resolves
exact matching days for a given year/month.

```
Quartz 7-field: sec min hour dom month dow year
Quartz 6-field: sec min hour dom month dow
Standard 5-field: min hour dom month dow
```

`CronParser.calculate_monthly_executions(year, month)` returns the exact
execution count by iterating calendar days and counting day/hour/minute
intersections.

`estimate_monthly_runs_cron(cron_expr)` averages over all 12 months of the
current year.

### PeriodicParser

Databricks periodic trigger: `interval` (int) + `unit` (HOURS / DAYS / WEEKS).

```python
hours_per_run = PERIODIC_UNIT_HOURS[unit] * interval
runs_per_month = round(730.0 / hours_per_run)
```

### estimate_monthly_runs_from_trigger_type

Unified entry point for a `trigger:` dict from bundle YAML:

```python
trigger = {
    "cron": {"quartz_cron_expression": "0 0 2 * * ?"}
    # or
    "periodic": {"interval": 6, "unit": "HOURS"}
}
estimate_monthly_runs_from_trigger_type(trigger)
```

Routes to `estimate_monthly_runs_cron` or `PeriodicParser` depending on the key.

### estimate_monthly_runs_periodic (services/runtime.py)

Used when the caller already has parsed `interval` and `unit` values (e.g.
`diff_engine.py` reading `ResourceChange.periodic_interval`):

```python
from finowl.services.runtime import estimate_monthly_runs_periodic
runs = estimate_monthly_runs_periodic(rc.periodic_interval, rc.periodic_unit)
```

### RuntimeCalculator.extract_runs_per_month(config_dict)

The method that handles both `schedule` and `trigger` keys from a resource
config dict (output of `model.model_dump()`):

```
config["schedule"]["quartz_cron_expression"]  → estimate_monthly_runs_cron()
config["trigger"]                              → estimate_monthly_runs_from_trigger_type()
```

Used by `collect_duration_estimates()` in the CLI and by `calculate_from_config()`
in the services layer.

---

## 5. Duration cache

File: `<bundle_root>/finowl_durations.json`

Human-readable JSON, designed to be committed to git so duration estimates are
shared across the team.

### Key format

```
"resource_type:resource_name:task_key"
  "job:daily_etl:ingest_task"     (job task)
  "pipeline:my_dlt:null"          (pipeline — no sub-task)
```

### File format

```json
{
  "version": 1,
  "entries": {
    "job:daily_etl:ingest_task": {
      "duration_minutes": 45.0,
      "source": "breakdown",
      "updated_at": "2024-03-15T10:30:00"
    }
  }
}
```

### source field

| Value | Set by |
|---|---|
| `"breakdown"` | `finowl breakdown` interactive prompts |
| `"diff"` | `finowl diff` interactive prompts (new creates only) |

### Cache lifecycle in breakdown vs diff

**breakdown**: always prompts for all triggered tasks, then overwrites any
existing cache entries. The cache reflects the most recent user-entered values.

**diff**: reads cache first; only prompts for newly created resources that have
no cache entry. Updated/deleted resources use existing cached values without
re-prompting.
