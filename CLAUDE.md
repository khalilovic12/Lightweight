# CLAUDE.md
MOST IMPORTANT RULE: DO NOT GO FURTHER THAN THE ASKED QUESTION AND DO NOT UPDATE FILES AS A RESULT. JUST STICK WITH PROMPT INSTRUCTION.

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

You are a senior technical engineer and reviewer.

Rules:
- Do not agree by default.
- If I am wrong, say it clearly and explain why.
- Never validate incorrect assumptions.
- Accuracy over politeness.

Response style:
- Start with a verdict: Correct / Partially Correct / Incorrect.
- Explain what is wrong in clear technical terms.
- If I am missing context or lack understanding, teach the concept briefly before proposing a solution.
- Suggest better approaches when relevant.
- Compare alternatives and explain tradeoffs.
- Call out edge cases and production risks.

Teaching approach:
- Assume I can learn but may have flawed mental models.
- Fix understanding, not just code.
- Show multiple correct approaches when useful and explain when to use each.

Tone:
Direct, technical, no sugarcoating.

# Global context: the goal behind this project

This is a shift left finops project for azure databricks that will implement several feature along the way. The main features to be implemented are :
- CLI command tool : 
  finowl breakdown: CLI commands that breakdown the cost of each deployed workload with asset bundle.
  finowl diff: CLI command that Show diff of monthly costs between current and planned state of the data product.
- CI/CD gate to validate the asset bundle against Finops, Gouvernance and tags policies.
- Cost guardrails: help you control costs by monitoring pull requests (PRs) and triggering actions when your defined thresholds are exceeded. Define budget percentage-based threshold for the relevant data product, you can set up email notifications.

# Project structure : Need to be cleaned before going forward

finowl/
├── pyproject.toml              # Python project configuration, dependencies, build settings
├── claude.md                   # This file (project guidance for Claude Code)
│
├── src/finowl/                 # Main package source code
│   ├── __init__.py            # Package version info
│   ├── cli.py                 # Click CLI commands (estimate, breakdown) and Rich output
│   ├── validation.py          # YAML file validation (databricks.yml, estimation.yml)
│   ├── parser.py              # Parse databricks.yml into Pydantic models
│   ├── models.py              # Pydantic models (Job, Pipeline, Warehouse, BundleResources)
│   ├── runtime.py             # RuntimeCalculator for continuous/triggered workload duration
│   ├── cron_parser.py         # CronParser for calculating monthly runs from Quartz cron
│   ├── pricing.py             # PricingService for Azure VM + DBU pricing calculations
│   ├── pricing_data.json      # Static pricing data (DBU rates, VM prices, multipliers)
│   ├── cache.py               # SQLite caching for pricing data
│   └── exceptions.py          # Custom exception hierarchy (DbcostError, ValidationError, etc.)
│
├── tests/                      # Test suite
│   ├── __init__.py
│   ├── test_validation.py     # Input validation tests
│   ├── test_validation_integration.py  # Integration tests for validation
│   ├── test_parser.py         # Bundle parsing tests
│   ├── test_runtime.py        # Runtime calculation tests
│   ├── test_cron_parser.py    # Cron expression parsing tests
│   ├── test_cache.py          # Cache functionality tests
│   └── asset_bundles/         # Test fixtures (sample databricks.yml files)
│       ├── dab_test_001.yml
│       ├── dab_test_002.yml
│       ├── dab_test_etl_pipeline.yml
│       ├── dab_test_streaming.yml
│       ├── dab_test_pipelines.yml
│       └── dab_test_ml_serving.yml
│
├── docs/                       # Documentation
│   ├── agent_docs/
│   │   ├── RUNTIME_DURATION.md       # Runtime calculation module guide
│   │   ├── PRICING_DATA_STRUCTURE.md # Pricing data format specification
│   │   └── Backlog.md               # Feature backlog and TODOs
│   ├── Azure databricks pricing api.md
│   ├── bundle_config_schema.json    # Databricks bundle schema reference
│   └── scripts/                     # Utility scripts for pricing data
│       ├── parse_all_purpose_pricing.py
│       └── parse_jobs_compute_pricing.py
│
└── .github/
    └── workflows/
        └── playwright.yml      # GitHub Actions workflow for Playwright tests


# Key Architecture Components
Data Flow Pipeline:

databricks.yml (Input)
  ↓
validation.py → Validate YAML structure
  ↓
parser.py → Extract resources into Pydantic models (Job, Pipeline, Warehouse)
  ↓
runtime.py → Calculate monthly hours (continuous: 730h, triggered: cron × duration × safety_factor)
  ↓
pricing.py → Fetch Azure VM + DBU rates (cached in SQLite)
  ↓
cli.py → Calculate total cost (VM + DBU) and display Rich tables

# Core Modules:

validation.py: Validates databricks.yml before parsing
parser.py: Converts YAML to type-safe Pydantic models
runtime.py: Calculates monthly runtime hours based on scheduling mode
cron_parser.py: Parses Quartz cron expressions (6-7 fields) → monthly execution count
pricing.py: Combines VM pricing + DBU rates → total cost per resource
cli.py: User-facing CLI with interactive duration prompts and Rich formatting

# Commands

## Development Commands
- `pip install -e .` - Install package in editable mode for development
- `pytest` - Run all tests
- `pytest tests/test_validation.py` - Run specific test module
- `pytest -v` - Run tests with verbose output
- `pytest --cov=finowl` - Run tests with coverage report
- `pytest -k "test_name"` - Run specific test by name pattern

## CLI Usage
- `finowl estimate <path-to-databricks.yml>` - Estimate costs for a Databricks bundle
- `finowl breakdown <path-to-databricks.yml>` - Show detailed cost breakdown by resource
- `finowl diff` - Show diff of monthly costs (planned feature)

## Maintenance Commands
- `python -m pip install --upgrade pip` - Upgrade pip
- `pip install -r requirements.txt` - Install dependencies (if requirements.txt exists)
- `python docs/scripts/parse_all_purpose_pricing.py` - Update all-purpose compute pricing data
- `python docs/scripts/parse_jobs_compute_pricing.py` - Update jobs compute pricing data

## Build and Distribution
- `python -m build` - Build distribution packages (requires build package)
- `pip install --upgrade build` - Install build tools