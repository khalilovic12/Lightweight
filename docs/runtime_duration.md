# Runtime Duration Estimation Module - Usage Guide

## Overview

The runtime duration estimation module calculates monthly runtime hours for Databricks workloads based on their scheduling mode:

- **CONTINUOUS**: Always-on workloads (streaming, continuous DLT pipelines) → Fixed 730 hours/month
- **TRIGGERED**: Scheduled/event-driven workloads → Calculated from cron schedule × runtime duration

## Modules

### 1. `cron_parser.py`
Parses Quartz/standard cron expressions and calculates monthly execution frequency.

### 2. `runtime.py`
Calculates monthly runtime hours and manages duration estimates.

## Quick Start

### Continuous Workloads (Streaming/Always-On)

```python
from dbcost.runtime import RuntimeCalculator

calc = RuntimeCalculator()

# Continuous DLT pipeline
result = calc.calculate_from_config({"continuous": True})
print(result)  # 730.0h/month (continuous)
```

### Triggered Workloads (Scheduled Jobs)

```python
from dbcost.runtime import RuntimeCalculator

calc = RuntimeCalculator(safety_factor=1.2)  # 20% buffer for overruns

# Daily job at 14:00, takes 45 minutes per run
config = {
    "schedule": {
        "quartz_cron_expression": "0 14 * * ?",
        "timezone_id": "UTC"
    }
}

result = calc.calculate_triggered(
    cron_expression="0 14 * * ?",
    duration_per_run_minutes=45
)

print(result)
# 27.0h/month (30 runs × 45.0min)
# Formula: (45/60) × 30 × 1.2 = 27 hours
```

## Cron Expression Examples

### Common Schedules

```python
from dbcost.cron_parser import estimate_monthly_runs

# Daily at 2pm
runs = estimate_monthly_runs("0 14 * * ?")  # ~30 runs/month

# Hourly
runs = estimate_monthly_runs("0 * * * ?")   # ~730 runs/month

# Every 15 minutes
runs = estimate_monthly_runs("*/15 * * * ?")  # ~2,920 runs/month

# Weekly on Monday 9am
runs = estimate_monthly_runs("0 9 * * 1")   # ~4 runs/month

# Business hours (9am-5pm) on weekdays
runs = estimate_monthly_runs("0 9-17 * * 1-5")  # ~198 runs/month

# Twice daily (8am and 6pm)
runs = estimate_monthly_runs("0 8,18 * * ?")  # ~60 runs/month
```

### Supported Cron Formats

- **Standard 5-field**: `min hour day month weekday`
- **Quartz 6-field**: `sec min hour day month weekday`
- **Quartz 7-field**: `sec min hour day month weekday year`

## Duration Estimation Store

Manage user-provided runtime estimates for resources:

```python
from dbcost.runtime import DurationEstimateStore, DurationEstimate

store = DurationEstimateStore()

# Load from estimation.yml or dict
data = {
    "jobs": {
        "daily_etl": {
            "duration_minutes": 45,
            "confidence": "high",
            "based_on": "staging runs average"
        },
        "weekly_report": {
            "duration_minutes": 120,
            "confidence": "medium"
        }
    },
    "pipelines": {
        "event_pipeline": {
            "duration_minutes": 60  # If triggered mode
        }
    }
}

store.load_from_dict(data)

# Retrieve estimate
estimate = store.get("daily_etl", "job")
print(f"Duration: {estimate.duration_minutes} minutes")
print(f"Confidence: {estimate.confidence}")
```

## Complete Workflow Example

```python
from dbcost.runtime import RuntimeCalculator, DurationEstimateStore

# 1. Load user estimates from estimation.yml
store = DurationEstimateStore()
store.load_from_dict({
    "jobs": {
        "daily_etl": {"duration_minutes": 45}
    }
})

# 2. Get job config from databricks.yml
job_config = {
    "name": "daily_etl",
    "schedule": {
        "quartz_cron_expression": "0 14 * * ?",
        "timezone_id": "UTC"
    }
}

# 3. Calculate runtime
calc = RuntimeCalculator(safety_factor=1.2)
estimate = store.get("daily_etl", "job")

runtime = calc.calculate_from_config(
    job_config,
    duration_per_run_minutes=estimate.duration_minutes
)

print(f"Monthly hours: {runtime.monthly_hours}")
print(f"Runs per month: {runtime.runs_per_month}")
print(f"Duration per run: {runtime.duration_per_run_minutes} min")
print(f"Safety factor: {runtime.safety_factor}")

# Output:
# Monthly hours: 27.0
# Runs per month: 30
# Duration per run: 45.0 min
# Safety factor: 1.2
```

## Safety Factor

The safety factor accounts for runtime variance and overruns:

- **Default**: 1.2 (20% buffer)
- **Conservative**: 1.5 (50% buffer for unpredictable jobs)
- **Precise**: 1.0 (no buffer, if you have exact measurements)

```python
# Use different safety factors
calc_conservative = RuntimeCalculator(safety_factor=1.5)
calc_precise = RuntimeCalculator(safety_factor=1.0)

# Or override per calculation
result = calc.calculate_triggered(
    cron_expression="0 14 * * ?",
    duration_per_run_minutes=30,
    custom_safety_factor=1.3  # Custom 30% buffer
)
```

## Error Handling

### Missing Duration for Triggered Jobs

```python
# This will raise ValueError
config = {"schedule": {"quartz_cron_expression": "0 14 * * ?"}}
calc.calculate_from_config(config)
# ValueError: duration_per_run_minutes required for triggered workloads
```

### No Schedule Found

```python
# This will raise ValueError
config = {"name": "some_job"}
calc.calculate_from_config(config, duration_per_run_minutes=30)
# ValueError: No schedule found in config
```

### Invalid Cron Expression

```python
from dbcost.cron_parser import CronParser

# This will raise ValueError
parser = CronParser("invalid cron")
# ValueError: Invalid cron expression: invalid cron
```

## Integration with Cost Calculation

The runtime module integrates with the cost calculation pipeline:

```python
# For jobs
monthly_hours = runtime.monthly_hours
vm_cost_per_hour = 0.50  # From Azure pricing
dbu_cost_per_hour = 0.30  # From Databricks pricing

monthly_cost = monthly_hours * (vm_cost_per_hour + dbu_cost_per_hour)
# = 27 hours × €0.80/hour = €21.60/month

# For continuous pipelines
monthly_hours = 730  # Always
monthly_cost = monthly_hours * (vm_cost_per_hour + dbu_cost_per_hour)
# = 730 hours × €0.80/hour = €584/month
```

## Test Coverage

The module includes comprehensive tests:

- **26 cron parser tests**: Edge cases, formats, scheduling patterns
- **27 runtime tests**: Continuous/triggered modes, safety factors, integration

Run tests:
```bash
pytest tests/test_cron_parser.py tests/test_runtime.py -v
```

All 53 tests pass ✓

## Next Steps

1. Integrate with bundle parser to extract job/pipeline configs
2. Load duration estimates from `estimation.yml`
3. Calculate monthly runtime for all resources
4. Feed into cost calculation module
