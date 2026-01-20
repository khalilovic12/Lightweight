# Databricks Bundle Validation Test

This directory contains a minimal Databricks Asset Bundle for testing bundle validation with the Databricks CLI.

## Purpose

Test the validation of [`tests/asset_bundles/dab_test_ml_serving.yml`](../asset_bundles/dab_test_ml_serving.yml) using the official Databricks CLI validation command.

## Structure

```
tests/validation_test/
├── databricks.yml          # Bundle configuration (copied from dab_test_ml_serving.yml)
├── notebooks/              # Stub notebooks for validation
│   ├── ml/
│   │   ├── feature_engineering.py
│   │   ├── model_validation.py
│   │   └── register_model.py
│   └── dlt/
│       └── batch_inference.py
├── dist/                   # Stub Python wheel
│   └── churn_model-2.0.0-py3-none-any.whl
└── README.md              # This file
```

## How to Validate

### Run Validation

```bash
cd tests/validation_test
databricks bundle validate
```

### Expected Output

```
Name: ml-training-pipeline
Target: default
Workspace:
  User: your.email@example.com
  Path: /Workspace/Users/your.email@example.com/.bundle/ml-training-pipeline/default

Validation OK!
```

## Key Changes from Original

The following fixes were applied to make the bundle valid:

### 1. Added Variable Defaults

```yaml
variables:
  env:
    default: "dev"
  catalog:
    default: "test_catalog"
  schema:
    default: "test_schema"
```

### 2. Fixed Deprecated Fields

- **Removed deprecated `trigger` block** (lines 103-107 in original)
  - The pipeline already has `continuous: false`
  - The `trigger` field is deprecated - use Jobs to schedule pipelines instead

- **Changed `target` to `schema`** (line 99 in original)
  - `target` is deprecated for pipeline schema specification
  - Use `schema` field instead

### 3. Added File Extensions to Notebook Paths

Changed:
```yaml
notebook_path: ./notebooks/ml/feature_engineering
```

To:
```yaml
notebook_path: ./notebooks/ml/feature_engineering.py
```

### 4. Created Stub Files

The CLI requires referenced files to exist and be valid:
- Notebooks must contain `# Databricks notebook source` header
- Python wheels must exist (even as empty files for validation)

## Validation Layers Compared

| Validation Type | What It Checks | Tool |
|-----------------|----------------|------|
| **dbcost validation** | YAML syntax only | `dbcost estimate` |
| **CLI validation** | Full schema + file references | `databricks bundle validate` |
| **IDE validation** | Real-time schema | VSCode + YAML extension |

## Common Validation Errors Fixed

### Error 1: Missing File Extensions
```
Error: notebook "notebooks/ml/feature_engineering" not found. Local notebook 
references are expected to contain one of the following file extensions: 
[.py, .r, .scala, .sql, .ipynb]
```

**Fix**: Add `.py` extension to all notebook paths.

### Error 2: Deprecated Field
```
Error: This field is deprecated (target)
```

**Fix**: Replace `target` with `schema` in pipeline configuration.

### Error 3: Not a Notebook
```
Error: expected a notebook for "resources.jobs.model_training_pipeline.tasks[0].
notebook_task.notebook_path" but got a file
```

**Fix**: Add Databricks notebook header (`# Databricks notebook source`) to Python files.

## Relationship to dbcost

The `dbcost` tool performs basic YAML validation:
- File exists
- Valid YAML syntax
- Non-empty content
- Root is a dictionary

**It does NOT validate:**
- Schema compliance (required fields, valid values)
- Resource references
- Databricks-specific rules
- File references

For full validation before deployment, always use `databricks bundle validate`.

## Learn More

- [Databricks Asset Bundles Documentation](https://docs.databricks.com/dev-tools/bundles/index.html)
- [Bundle Configuration Schema](../../docs/bundle_config_schema.json)
- [How to Schedule Pipelines](https://learn.microsoft.com/en-us/azure/databricks/jobs/pipeline)
