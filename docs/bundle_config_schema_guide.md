# bundle_config_schema.json — Reading Guide

> **Purpose:** Reference prompt for Claude Code to efficiently navigate `docs/bundle_config_schema.json` without loading the full file into context.
>
> File stats: **542 KB**, **10,436 lines** — never read in full. Always extract targeted subtrees.

---

## Schema Architecture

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

### Top-level config keys
`artifacts`, `bundle`, `environments`, `experimental`, `include`, `permissions`, `presets`, `resources`, `run_as`, `scripts`, `sync`, `targets`, `variables`, `workspace`

### YAML key → Type name mapping

> Level 1 returns **snake_case YAML keys**. Level 3 requires **PascalCase Go type names**. Use this table to translate.

| YAML key (Level 1) | Type name (Level 3) |
|---|---|
| `apps` | `App` |
| `clusters` | `Cluster` |
| `dashboards` | `Dashboard` |
| `database_catalogs` | `DatabaseCatalog` |
| `database_instances` | `DatabaseInstance` |
| `experiments` | `MlflowExperiment` |
| `jobs` | `Job` |
| `model_serving_endpoints` | `ModelServingEndpoint` |
| `models` | `MlflowModel` |
| `pipelines` | `Pipeline` |
| `quality_monitors` | `QualityMonitor` |
| `registered_models` | `RegisteredModel` |
| `schemas` | `Schema` |
| `secret_scopes` | `SecretScope` |
| `sql_warehouses` | `SqlWarehouse` |
| `synced_database_tables` | `SyncedDatabaseTable` |
| `volumes` | `Volume` |

---

## Golden Rule: `oneOf` Convention

Every type uses `oneOf` with exactly 2 entries:
- `oneOf[0]` — **real typed object** with `properties` ✅ always use this
- `oneOf[1]` — variable interpolation pattern (`"${var}"`) — no properties

---

## jq Navigation Commands

### Level 0 — Verify available keys in the config sub-namespace (use when unsure of a type name)
```bash
jq '."$defs"."github.com".databricks.cli.bundle.config | keys' \
  docs/bundle_config_schema.json
```

### Level 1 — List all resource types (apps, jobs, pipelines…)
```bash
jq '."$defs"."github.com".databricks.cli.bundle."config.Resources".oneOf[0].properties | keys' \
  docs/bundle_config_schema.json
```

### Level 2 — Inspect a resource type entry (description + $ref)
```bash
# Replace `jobs` with any resource type name from Level 1
jq '."$defs"."github.com".databricks.cli.bundle."config.Resources".oneOf[0].properties.jobs' \
  docs/bundle_config_schema.json
```

### Level 3 — List properties of a specific resource
```bash
# Replace `Job` with any resource type (Job, Pipeline, Cluster, App…)
jq '."$defs"."github.com".databricks.cli.bundle.config."resources.Job".oneOf[0].properties | keys' \
  docs/bundle_config_schema.json
```

### Level 4 — Inspect a specific field of a resource
```bash
# Replace `Job` and `tasks` with your target resource and field
jq '."$defs"."github.com".databricks.cli.bundle.config."resources.Job".oneOf[0].properties.tasks' \
  docs/bundle_config_schema.json
```

### Level 5 — List properties of a top-level config type (bundle, workspace, target…)
```bash
# Replace `config.Workspace` with any config.* type
jq '."$defs"."github.com".databricks.cli.bundle."config.Workspace".oneOf[0].properties | keys' \
  docs/bundle_config_schema.json
```

### Level 6 — Inspect a specific field of a config type
```bash
jq '."$defs"."github.com".databricks.cli.bundle."config.Workspace".oneOf[0].properties.host' \
  docs/bundle_config_schema.json
```

---

## Path Cheat Sheet

| What you want | jq base path |
|---|---|
| Top-level resource types | `."$defs"."github.com".databricks.cli.bundle."config.Resources".oneOf[0].properties` |
| A resource's fields (Job, Pipeline…) | `."$defs"."github.com".databricks.cli.bundle.config."resources.<Type>".oneOf[0].properties` |
| A config section's fields (Workspace, Bundle…) | `."$defs"."github.com".databricks.cli.bundle."config.<Type>".oneOf[0].properties` |
| Variable types | `."$defs"."github.com".databricks.cli.bundle.config."variable.<Type>".oneOf[0].properties` |

---

## Reading Strategy

1. **Never load the full file.** Use `jq` to extract only the subtree you need.
2. **Start from Level 1** to orient yourself, then drill down level by level.
3. **Follow `$ref` values** — they point to paths within `$defs` using the pattern `#/$defs/<path>`. Convert slashes to dots for jq.
4. **Always use `oneOf[0]`** for real property definitions.
5. **SDK types** (deeply nested Databricks SDK types) live at:
   ```bash
   ."$defs"."github.com"."databricks-sdk-go"...
   ```
   Trace the `$ref` from a resource field to find the exact path.
