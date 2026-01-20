# dbcost

A shift-left FinOps CLI tool for Azure Databricks that helps estimate and control costs for Databricks Asset Bundles.

## Overview

dbcost is a cost estimation and governance tool designed to help data teams understand and control their Azure Databricks spending before deploying workloads. It analyzes Databricks Asset Bundle configurations and provides detailed cost breakdowns based on Azure pricing.

## Features

### Current Features
- **Cost Estimation**: Calculate monthly costs for Databricks workloads defined in `databricks.yml`
- **Detailed Breakdown**: View cost breakdowns by resource type (Jobs, Pipelines, Warehouses)
- **Runtime Calculation**: Automatically calculate runtime hours based on:
  - Continuous workloads (730 hours/month)
  - Triggered workloads (parsed from Quartz cron expressions)
- **Azure Pricing**: Accurate pricing based on:
  - VM instance types and sizes
  - DBU (Databricks Unit) rates
  - Workload tiers (Standard, Premium)
  - Regional pricing

### Planned Features
- **Cost Diff**: Compare monthly costs between current and planned states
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

### Estimate Costs
Estimate the monthly cost of a Databricks Asset Bundle:
```bash
dbcost estimate path/to/databricks.yml
```

### Cost Breakdown
Get a detailed breakdown of costs by resource:
```bash
dbcost breakdown path/to/databricks.yml
```

### Cost Diff (Coming Soon)
Compare costs between current and planned states:
```bash
dbcost diff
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

The tool follows a clear data flow pipeline:

1. **Validation** (`validation.py`) - Validates YAML structure
2. **Parsing** (`parser.py`) - Extracts resources into type-safe Pydantic models
3. **Runtime Calculation** (`runtime.py`) - Calculates monthly runtime hours
4. **Pricing** (`pricing.py`) - Fetches Azure VM and DBU rates (cached in SQLite)
5. **CLI Output** (`cli.py`) - Displays formatted cost tables using Rich

For more details, see [CLAUDE.md](CLAUDE.md).

## Development

### Running Tests
```bash
# Run all tests
pytest

# Run specific test module
pytest tests/test_validation.py

# Run with verbose output
pytest -v

# Run with coverage
pytest --cov=dbcost
```

### Project Structure
```
dbcost/
├── src/dbcost/          # Main package
│   ├── cli.py           # Click CLI commands
│   ├── validation.py    # YAML validation
│   ├── parser.py        # Bundle parsing
│   ├── models.py        # Pydantic models
│   ├── runtime.py       # Runtime calculations
│   ├── cron_parser.py   # Cron expression parsing
│   ├── pricing.py       # Pricing service
│   └── cache.py         # SQLite caching
├── tests/               # Test suite
├── docs/                # Documentation
└── pyproject.toml       # Project configuration
```

## Contributing

Contributions are welcome! Please ensure:
- All tests pass (`pytest`)
- Code follows existing patterns
- New features include tests
- Documentation is updated

## License

[Add license information]

## Support

For issues and feature requests, please use the GitHub issue tracker.
