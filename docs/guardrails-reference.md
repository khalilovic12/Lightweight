# Guardrails Reference

The guardrails config lives at `.finowl/guardrails.yml`. It has two top-level sections: `cost` and `governance`.

JSON Schema: `src/finowl/guardrails.schema.json`

---

## Top-level structure

```yaml
version: "1.0"       # required
cost: ...            # required
governance: ...      # optional — defaults to no rules
```

---

## `cost` section

Defines budget thresholds that trigger an action when a cost change exceeds a limit.

```yaml
cost:
  currency: EUR      # optional, default: EUR
  thresholds:        # required, at least one entry
    - name: ...
      type: ...
      value: ...
      action: ...
```

### Threshold fields

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | yes | Identifier for this threshold |
| `type` | `percentage` \| `absolute` | yes | Whether `value` is a % increase or an absolute amount |
| `value` | number > 0 | yes | The limit |
| `action` | `block` \| `warn` | yes | What to do when exceeded |

**`percentage`** — triggers when the monthly cost increase exceeds `value` percent of the baseline.

**`absolute`** — triggers when the monthly cost increase exceeds `value` in the configured currency.

### Example

```yaml
cost:
  currency: EUR
  thresholds:
    - name: hard-cap
      type: absolute
      value: 500
      action: block

    - name: soft-warning
      type: percentage
      value: 20
      action: warn
```

---

## `governance` section

Defines rules evaluated against the asset bundle. Each rule has a `type` that determines which fields apply.

```yaml
governance:
  rules:
    - name: ...
      type: ...
      action: block | warn
      # type-specific fields...
```

**`action`** applies to all rule types:
- `block` — evaluation fails, CI gate is blocked
- `warn` — violation is reported but evaluation passes

---

## Rule types

### `required_tag`

Checks that a specific tag key (and optionally its value) is present on the targeted Databricks resource surfaces.

```yaml
- name: team-tag-on-compute
  type: required_tag
  action: block
  key: "team"
  scope: [job_compute, pipeline_compute]
  enforcement: allowlist
  allowed_values: ["data-engineering", "ml", "platform"]
```

#### Fields

| Field | Type | Required | Default | Description |
|---|---|---|---|---|
| `key` | string | yes | — | Tag key that must be present |
| `scope` | list of surfaces | yes | — | Which tag surfaces to check (see below) |
| `enforcement` | enum | no | `unlimited` | Value constraint mode (see below) |
| `value` | string | only for `fixed` | — | Exact required value |
| `allowed_values` | list of strings | only for `allowlist` | — | Accepted values |
| `blocked_values` | list of strings | only for `blocklist` | — | Rejected values |
| `pattern` | string (regex) | only for `regex` | — | Python `re.fullmatch` pattern |

#### `scope` — tag surfaces

| Surface | What is checked |
|---|---|
| `job` | `resources.jobs.<n>.tags` |
| `job_compute` | `custom_tags` on all clusters of each job |
| `pipeline` | `resources.pipelines.<n>.tags` |
| `pipeline_compute` | `custom_tags` on all clusters of each pipeline |
| `warehouse` | `resources.warehouses.<n>.tags` |

One result is produced per surface. A rule with `scope: [job, warehouse]` produces two results.

#### `enforcement` modes

| Mode | Passes when tag value… | Companion field |
|---|---|---|
| `unlimited` | exists (any value) | none |
| `fixed` | equals `value` exactly | `value` |
| `allowlist` | is in `allowed_values` | `allowed_values` |
| `blocklist` | is not in `blocked_values` | `blocked_values` |
| `regex` | matches `re.fullmatch(pattern, value)` | `pattern` |

In all modes, a **missing tag key is always a violation**.

Only the companion field for the chosen mode may be set — providing a field for a different mode is a validation error.

#### Examples

```yaml
# Any value accepted — just presence required
- name: owner-tag
  type: required_tag
  action: warn
  key: "owner"
  scope: [job, pipeline, warehouse]
  enforcement: unlimited

# Exact value
- name: region-fixed
  type: required_tag
  action: block
  key: "region"
  scope: [job_compute]
  enforcement: fixed
  value: "westeurope"

# Allowlist
- name: team-tag
  type: required_tag
  action: block
  key: "team"
  scope: [job, job_compute, pipeline, pipeline_compute, warehouse]
  enforcement: allowlist
  allowed_values: ["data-engineering", "ml", "platform", "analytics"]

# Blocklist — no prod tags on warehouse
- name: no-prod-on-warehouse
  type: required_tag
  action: warn
  key: "environment"
  scope: [warehouse]
  enforcement: blocklist
  blocked_values: ["prod", "production"]

# Regex — cost center format
- name: cost-center-format
  type: required_tag
  action: block
  key: "cost_center"
  scope: [job, pipeline]
  enforcement: regex
  pattern: "^CC-[0-9]{4}$"
```

---

### `required_compute_policy`

Checks that every compute cluster in the bundle has a Databricks cluster policy attached (`policy_id` set). Covers job shared clusters, per-task inline clusters, and pipeline clusters.

Clusters with a policy are listed in the audit output (`info_resources`). Clusters without a policy appear in `violated_resources`.

```yaml
- name: compute-policy-required
  type: required_compute_policy
  action: block
```

#### Fields

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | yes | Identifier |
| `action` | `block` \| `warn` | yes | What to do when a cluster has no policy |

No other fields. The check covers all compute surfaces automatically.

---

### `naming_convention`

Checks that all job, pipeline, and warehouse names match a regex pattern and optionally a maximum length.

```yaml
- name: resource-naming-convention
  type: naming_convention
  action: warn
  pattern: "^[A-Za-z][A-Za-z0-9 _\\-]*$"
  max_length: 128
```

#### Fields

| Field | Type | Required | Description |
|---|---|---|---|
| `pattern` | string (regex) | yes | Python `re.fullmatch` pattern resource names must satisfy |
| `max_length` | integer > 0 | no | Maximum allowed name length |

The pattern is validated at load time — an invalid regex is a configuration error.
