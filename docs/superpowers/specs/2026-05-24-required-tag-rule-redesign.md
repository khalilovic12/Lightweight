# Governance Rules Redesign — Tag Scope, Enforcement & Compute Policy

**Status:** Approved  
**Date:** 2026-05-24

---

## Problem

Three problems with the current governance rules:

1. The `required_tag` rule applies to all tag surfaces simultaneously — no way to target a specific surface (job resource vs compute vs warehouse).
2. The `Pipeline` model is missing a `tags` field, so `pipeline.tags` is never evaluated.
3. The only value constraint is an allowlist (`allowed_values`). No support for fixed, blocklist, or regex enforcement.
4. The compute rules (`max_workers`, `allowed_node_types`, `spot_policy`) try to replicate constraints that Databricks cluster policies already enforce centrally. The right governance check is: does each compute cluster have a policy attached?

---

## Tag Surfaces in a Bundle

Five distinct tag surfaces exist in a Databricks Asset Bundle:

| Surface key | Field in bundle | Max tags | Databricks behaviour |
|---|---|---|---|
| `job` | `resources.jobs.<n>.tags` | 25 | Forwarded to cluster as cluster tags |
| `job_compute` | `job_clusters[].new_cluster.custom_tags` / `tasks[].new_cluster.custom_tags` | 45 | Direct tags on Azure VMs |
| `pipeline` | `resources.pipelines.<n>.tags` | 25 | Forwarded to cluster as cluster tags |
| `pipeline_compute` | `pipelines.<n>.clusters[].custom_tags` | 45 | Direct tags on Azure VMs |
| `warehouse` | `resources.warehouses.<n>.tags` | varies | Warehouse-level tags |

---

## Design

### 1. Model changes (`domain/guardrails.py`)

**`RequiredTagRule`** — `allowed_values` is removed and replaced by `enforcement` + mode-specific fields. `scope` becomes a required field; omitting it is a Pydantic validation error.

```python
class RequiredTagRule(BaseModel):
    name: str
    type: Literal["required_tag"]
    action: Literal["block", "warn"]
    key: str
    scope: List[Literal["job", "job_compute", "pipeline", "pipeline_compute", "warehouse"]]
    enforcement: Literal["unlimited", "fixed", "allowlist", "blocklist", "regex"] = "unlimited"
    # enforcement-specific fields — validated by @model_validator:
    value: Optional[str] = None           # required when enforcement=fixed
    allowed_values: Optional[List[str]] = None  # required when enforcement=allowlist
    blocked_values: Optional[List[str]] = None  # required when enforcement=blocklist
    pattern: Optional[str] = None         # required when enforcement=regex; must be valid regex
```

A `@model_validator(mode="after")` enforces:
- The companion field for the chosen enforcement mode is present and non-empty.
- Fields for other enforcement modes are absent (or None).
- When `enforcement=regex`, `pattern` is a valid Python regex (compiled and validated).

Enforcement semantics:

| Mode | Passes when tag value… |
|---|---|
| `unlimited` | exists (any value) |
| `fixed` | equals `value` exactly |
| `allowlist` | is in `allowed_values` |
| `blocklist` | is not in `blocked_values` |
| `regex` | matches `re.fullmatch(pattern, value)` |

In all modes, a missing tag key is always a violation.

### 2. Model fix (`domain/models.py`)

`Pipeline` is missing the `tags` field. Add:

```python
class Pipeline(BaseModel):
    name: str
    tags: Dict[str, str] = Field(default_factory=dict)  # was missing
    clusters: List[PipelineClusterConfig] = ...
    ...
```

### 2b. Parser fix (`services/parser.py` or equivalent)

The parser that converts `databricks.yml` into `BundleResources` must also extract `pipeline.tags` when building `Pipeline` instances. Without this, the model field will always be an empty dict regardless of what is in the YAML.

### 3. `RuleResult` change (`services/governance_evaluator.py`)

Add a nullable `scope` field:

```python
@dataclass
class RuleResult:
    rule_name: str
    rule_type: str
    action: str
    status: str          # "PASS" | "WARN" | "FAIL"
    violated_resources: List[str]
    detail: str
    scope: Optional[str] = None  # set for required_tag rules; None for all other rule types
```

### 4. Evaluator changes (`services/governance_evaluator.py`)

**`evaluate()`** — `RequiredTagRule` is handled outside the generic `_dispatch()` loop. For each rule, iterate over `rule.scope` and produce one `RuleResult` per surface:

```python
for rule in rules:
    if isinstance(rule, RequiredTagRule):
        for surface in rule.scope:
            violated = self._check_surface(rule, surface, resources)
            status = "PASS" if not violated else ("FAIL" if rule.action == "block" else "WARN")
            rule_results.append(RuleResult(
                rule_name=rule.name,
                rule_type=rule.type,
                action=rule.action,
                status=status,
                violated_resources=violated,
                detail=self._detail(rule, violated),
                scope=surface,
            ))
    else:
        ...  # unchanged for max_workers, allowed_node_types, spot_policy, naming_convention
```

**`_check_surface(rule, surface, resources)`** — replaces `_check_required_tag()`:

```python
if surface == "job":          → check job.tags for each job
if surface == "job_compute":  → check custom_tags on all clusters of each job
if surface == "pipeline":     → check pipeline.tags for each pipeline
if surface == "pipeline_compute": → check custom_tags on all clusters of each pipeline
if surface == "warehouse":    → check warehouse.tags for each warehouse
```

**`_tag_passes(rule, tags)`** — updated for all enforcement modes:

```python
def _tag_passes(rule: RequiredTagRule, tags: dict) -> bool:
    if rule.key not in tags:
        return False
    val = tags[rule.key]
    if rule.enforcement == "unlimited":  return True
    if rule.enforcement == "fixed":      return val == rule.value
    if rule.enforcement == "allowlist":  return val in rule.allowed_values
    if rule.enforcement == "blocklist":  return val not in rule.blocked_values
    if rule.enforcement == "regex":      return bool(re.fullmatch(rule.pattern, val))
    return True
```

**`_detail(rule, violated)`** — updated to include enforcement constraint in the message, e.g.:
- `"required tag 'team' (allowlist: ['data-engineering', 'ml'])"`
- `"required tag 'environment' (blocklist: ['prod', 'production'])"`
- `"required tag 'cost_center' (regex: '^CC-[0-9]{4}$')"`
- `"required tag 'owner' (fixed: 'platform')"`
- `"required tag 'project' missing"`

---

## YAML format

```yaml
governance:
  rules:
    - name: team-tag-on-compute
      type: required_tag
      action: block
      scope: [job_compute, pipeline_compute]
      key: "team"
      enforcement: allowlist
      allowed_values: ["data-engineering", "ml", "platform", "analytics"]

    - name: env-tag-no-prod-on-warehouse
      type: required_tag
      action: warn
      scope: [warehouse]
      key: "environment"
      enforcement: blocklist
      blocked_values: ["prod", "production"]

    - name: cost-center-format
      type: required_tag
      action: block
      scope: [job, pipeline, warehouse]
      key: "cost_center"
      enforcement: regex
      pattern: "^CC-[0-9]{4}$"

    - name: owner-tag-any-value
      type: required_tag
      action: warn
      scope: [job, job_compute, pipeline, pipeline_compute, warehouse]
      key: "owner"
      enforcement: unlimited
```

---

## Backward compatibility

**Breaking change.** Existing `guardrails.yml` files using `required_tag` without a `scope` field will fail to load with a Pydantic validation error. Users must add `scope` to each rule. The old `allowed_values` field is removed; rules using it must be migrated to `enforcement: allowlist` with `allowed_values`.

The `.finowl/guardrails.yml` in this repository uses the old format and must be updated as part of this implementation.

---

## Testing

**`test_guardrails.py` — model validation:**
- `scope` missing → Pydantic error
- Each enforcement mode: companion field missing → Pydantic error
- `enforcement: regex` with invalid pattern → `ValueError`
- `enforcement: unlimited` with no extra fields → valid
- `enforcement: allowlist` with `allowed_values` present → valid

**`test_governance_evaluator.py` — evaluator:**
- Each surface in isolation: pass and fail case
- Each enforcement mode: pass and fail case
- Rule with `scope: [job, warehouse]` → exactly 2 `RuleResult` entries with correct `scope` field
- `pipeline.tags` surface now evaluated (regression test)
- `RuleResult.scope` is `None` for `naming_convention` and other non-tag rule types
- `passed=False` when any block-action surface has violations

**Integration:**
- Load a `guardrails.yml` with scoped enforcement rules → evaluate against a fixture bundle → correct violations reported per surface

---

## Part 2: Compute Policy Rule

### Problem

`max_workers`, `allowed_node_types`, and `spot_policy` rules duplicate constraints that Databricks cluster policies already enforce centrally. These rules are removed and replaced with a single rule that checks whether each compute cluster has a cluster policy attached.

### Removed rules

- `MaxWorkersRule` and `_check_max_workers()`
- `AllowedNodeTypesRule` and `_check_allowed_node_types()`
- `SpotPolicyRule` and `_check_spot_policy()`

### New rule: `required_compute_policy`

**`domain/guardrails.py`** — new model, no parameters beyond `name`/`type`/`action`:

```python
class RequiredComputePolicyRule(BaseModel):
    name: str
    type: Literal["required_compute_policy"]
    action: Literal["block", "warn"]
```

Added to the `GovernanceRule` discriminated union.

**`domain/models.py`** — `policy_id` added as explicit typed fields (previously swallowed by `extra: allow`):

```python
class ClusterConfig(BaseModel):
    ...
    policy_id: Optional[str] = None

class PipelineClusterConfig(BaseModel):
    ...
    policy_id: Optional[str] = None
```

**`services/governance_evaluator.py` — `RuleResult`** — new optional field for audit output (empty for all other rule types):

```python
@dataclass
class RuleResult:
    ...
    info_resources: List[str] = field(default_factory=list)
```

**Evaluator output:**
- `info_resources`: one entry per cluster with a policy — `"job:etl-job (cluster) → policy: policy-0012abc"`
- `violated_resources`: one entry per cluster with no policy — `"job:bad-job (cluster) → no policy"`
- `status`: `PASS` if `violated_resources` is empty, else `FAIL`/`WARN` per `action`
- `scope`: `None` (this rule always covers all compute surfaces)

Surfaces checked: job shared clusters (`job_clusters[].new_cluster`), per-task inline clusters (`tasks[].new_cluster`), pipeline clusters (`clusters[].policy_id`).

**YAML:**

```yaml
- name: compute-policy-required
  type: required_compute_policy
  action: block
```

### Backward compatibility

**Breaking change.** `max_workers`, `allowed_node_types`, and `spot_policy` rule types are removed. Any `guardrails.yml` using them will fail to load. Users must replace them with a single `required_compute_policy` rule.

The `.finowl/guardrails.yml` in this repository uses all three removed rule types and must be updated.

### Testing additions

**`test_guardrails.py`:**
- `required_compute_policy` loads correctly with `action: block` and `action: warn`
- Removed rule types (`max_workers`, `allowed_node_types`, `spot_policy`) → Pydantic validation error when used

**`test_governance_evaluator.py`:**
- Job cluster with `policy_id` set → appears in `info_resources`, not in `violated_resources`
- Job cluster with no `policy_id` → appears in `violated_resources`
- Pipeline cluster with `policy_id` set → appears in `info_resources`
- Pipeline cluster with no `policy_id` → appears in `violated_resources`
- Mixed bundle (some clusters compliant, some not) → correct split between `info_resources` and `violated_resources`
- `action: block` with violations → `status=FAIL`, `passed=False`
- `action: warn` with violations → `status=WARN`, `passed=True`
- `info_resources` is empty for all other rule types (`required_tag`, `naming_convention`)
