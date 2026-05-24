# Governance Rules Redesign — Scope, Enforcement & Compute Policy

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Redesign governance rules to support per-surface tag enforcement (scope + enforcement modes) and replace the three compute-specific rules (`max_workers`, `allowed_node_types`, `spot_policy`) with a single cluster policy attachment check.

**Architecture:** Four layers touched independently: domain models (`models.py`, `guardrails.py`), evaluator logic and result dataclass (`governance_evaluator.py`), the live config file (`.finowl/guardrails.yml`), and existing reader tests. New tests land in `tests/unit/test_guardrails.py` and `tests/unit/test_governance_evaluator.py`. TDD throughout.

**Tech Stack:** Python 3.11+, Pydantic v2, pytest

---

## File Map

| Action | Path | Responsibility |
|---|---|---|
| Modify | `src/finowl/domain/models.py` | Add `Pipeline.tags`, `ClusterConfig.policy_id`, `PipelineClusterConfig.policy_id` |
| Modify | `src/finowl/domain/guardrails.py` | Redesign `RequiredTagRule`; remove 3 compute rules; add `RequiredComputePolicyRule` |
| Modify | `src/finowl/services/governance_evaluator.py` | Add `scope`+`info_resources` to `RuleResult`; refactor `evaluate()`; add `_check_surface()`, `_check_compute_policy()`, `_tag_passes()` |
| Modify | `.finowl/guardrails.yml` | Migrate to new rule format |
| Create | `tests/unit/test_guardrails.py` | Pydantic model validation tests |
| Create | `tests/unit/test_governance_evaluator.py` | Evaluator behaviour tests |
| Modify | `tests/unit/test_guardrails_reader.py` | Add tests for new/removed rule types |

---

### Task 1: Domain model field additions

**Files:**
- Modify: `src/finowl/domain/models.py`
- Create: `tests/unit/test_governance_evaluator.py`

- [ ] **Step 1: Write failing tests**

Create `tests/unit/test_governance_evaluator.py`:

```python
"""Tests for GovernanceEvaluator and supporting domain models."""
import pytest
from finowl.domain.models import (
    ClusterConfig, PipelineClusterConfig, Pipeline,
    Job, JobCluster, Warehouse, BundleResources,
)


class TestModelFields:
    def test_cluster_config_has_policy_id(self):
        c = ClusterConfig(node_type_id="Standard_D4s_v3", policy_id="policy-abc")
        assert c.policy_id == "policy-abc"

    def test_cluster_config_policy_id_defaults_none(self):
        c = ClusterConfig(node_type_id="Standard_D4s_v3")
        assert c.policy_id is None

    def test_pipeline_cluster_has_policy_id(self):
        c = PipelineClusterConfig(node_type_id="Standard_D4s_v3", policy_id="policy-xyz")
        assert c.policy_id == "policy-xyz"

    def test_pipeline_cluster_policy_id_defaults_none(self):
        c = PipelineClusterConfig(node_type_id="Standard_D4s_v3")
        assert c.policy_id is None

    def test_pipeline_has_tags(self):
        p = Pipeline(name="my-pipeline", tags={"team": "data-eng"}, clusters=[])
        assert p.tags == {"team": "data-eng"}

    def test_pipeline_tags_default_empty(self):
        p = Pipeline(name="my-pipeline", clusters=[])
        assert p.tags == {}
```

- [ ] **Step 2: Run tests to confirm they fail**

```bash
pytest tests/unit/test_governance_evaluator.py::TestModelFields -v
```

Expected: 6 failures — `ClusterConfig` has no `policy_id`, `Pipeline` has no `tags`.

- [ ] **Step 3: Add the missing fields to `src/finowl/domain/models.py`**

In `ClusterConfig` (around line 35), add after `custom_tags`:
```python
    custom_tags: Dict[str, str] = Field(default_factory=dict)
    policy_id: Optional[str] = None
```

In `PipelineClusterConfig` (around line 123), add after `custom_tags`:
```python
    custom_tags: Dict[str, str] = Field(default_factory=dict)
    policy_id: Optional[str] = None
```

In `Pipeline` (around line 138), add after `name`:
```python
    name: str
    tags: Dict[str, str] = Field(default_factory=dict)
```

- [ ] **Step 4: Run tests to confirm they pass**

```bash
pytest tests/unit/test_governance_evaluator.py::TestModelFields -v
```

Expected: 6 passed.

- [ ] **Step 5: Run full suite to check no regressions**

```bash
pytest -x -q
```

Expected: all previously passing tests still pass.

- [ ] **Step 6: Commit**

```bash
git add src/finowl/domain/models.py tests/unit/test_governance_evaluator.py
git commit -m "feat: add Pipeline.tags, ClusterConfig.policy_id, PipelineClusterConfig.policy_id"
```

---

### Task 2: Guardrails domain redesign

**Files:**
- Modify: `src/finowl/domain/guardrails.py`
- Create: `tests/unit/test_guardrails.py`

- [ ] **Step 1: Write failing tests**

Create `tests/unit/test_guardrails.py`:

```python
"""Tests for guardrails domain models."""
import pytest
from pydantic import ValidationError
from finowl.domain.guardrails import RequiredTagRule, RequiredComputePolicyRule, GovernanceRule
from pydantic import TypeAdapter

_GA = TypeAdapter(GovernanceRule)


def _base(**kwargs):
    return {"name": "t", "type": "required_tag", "action": "block", "key": "team", **kwargs}


class TestRequiredTagRuleScope:
    def test_scope_required(self):
        with pytest.raises(ValidationError):
            RequiredTagRule(name="t", type="required_tag", action="block",
                            key="team", enforcement="unlimited")

    def test_scope_single_surface_valid(self):
        r = RequiredTagRule(**_base(scope=["job"], enforcement="unlimited"))
        assert r.scope == ["job"]

    def test_scope_multi_surface_valid(self):
        r = RequiredTagRule(**_base(scope=["job", "warehouse"], enforcement="unlimited"))
        assert r.scope == ["job", "warehouse"]

    def test_invalid_scope_value_rejected(self):
        with pytest.raises(ValidationError):
            RequiredTagRule(**_base(scope=["unknown_surface"], enforcement="unlimited"))


class TestRequiredTagRuleEnforcement:
    def test_unlimited_default(self):
        r = RequiredTagRule(**_base(scope=["job"]))
        assert r.enforcement == "unlimited"

    def test_unlimited_no_extra_fields_valid(self):
        r = RequiredTagRule(**_base(scope=["job"], enforcement="unlimited"))
        assert r.value is None
        assert r.allowed_values is None

    def test_fixed_requires_value(self):
        with pytest.raises(ValidationError, match="'value'"):
            RequiredTagRule(**_base(scope=["job"], enforcement="fixed"))

    def test_fixed_with_value_valid(self):
        r = RequiredTagRule(**_base(scope=["job"], enforcement="fixed", value="prod"))
        assert r.value == "prod"

    def test_allowlist_requires_allowed_values(self):
        with pytest.raises(ValidationError, match="'allowed_values'"):
            RequiredTagRule(**_base(scope=["job"], enforcement="allowlist"))

    def test_allowlist_with_values_valid(self):
        r = RequiredTagRule(**_base(scope=["job"], enforcement="allowlist",
                                    allowed_values=["a", "b"]))
        assert r.allowed_values == ["a", "b"]

    def test_blocklist_requires_blocked_values(self):
        with pytest.raises(ValidationError, match="'blocked_values'"):
            RequiredTagRule(**_base(scope=["job"], enforcement="blocklist"))

    def test_blocklist_with_values_valid(self):
        r = RequiredTagRule(**_base(scope=["job"], enforcement="blocklist",
                                    blocked_values=["prod"]))
        assert r.blocked_values == ["prod"]

    def test_regex_requires_pattern(self):
        with pytest.raises(ValidationError, match="'pattern'"):
            RequiredTagRule(**_base(scope=["job"], enforcement="regex"))

    def test_regex_valid_pattern(self):
        r = RequiredTagRule(**_base(scope=["job"], enforcement="regex",
                                    pattern="^CC-[0-9]{4}$"))
        assert r.pattern == "^CC-[0-9]{4}$"

    def test_regex_invalid_pattern_raises(self):
        with pytest.raises(ValidationError, match="Invalid regex"):
            RequiredTagRule(**_base(scope=["job"], enforcement="regex", pattern="[invalid"))

    def test_stray_field_for_wrong_mode_raises(self):
        with pytest.raises(ValidationError):
            RequiredTagRule(**_base(scope=["job"], enforcement="unlimited",
                                    allowed_values=["a", "b"]))


class TestRequiredComputePolicyRule:
    def test_loads_with_block_action(self):
        r = RequiredComputePolicyRule(name="t", type="required_compute_policy", action="block")
        assert r.type == "required_compute_policy"

    def test_loads_with_warn_action(self):
        r = RequiredComputePolicyRule(name="t", type="required_compute_policy", action="warn")
        assert r.action == "warn"


class TestRemovedRuleTypes:
    def test_max_workers_type_rejected(self):
        with pytest.raises(ValidationError):
            _GA.validate_python({"name": "t", "type": "max_workers",
                                  "action": "block", "value": 10})

    def test_allowed_node_types_rejected(self):
        with pytest.raises(ValidationError):
            _GA.validate_python({"name": "t", "type": "allowed_node_types",
                                  "action": "warn", "values": ["Standard_D4s_v3"]})

    def test_spot_policy_rejected(self):
        with pytest.raises(ValidationError):
            _GA.validate_python({"name": "t", "type": "spot_policy",
                                  "action": "warn", "allowed_types": ["SPOT_AZURE"]})
```

- [ ] **Step 2: Run tests to confirm they fail**

```bash
pytest tests/unit/test_guardrails.py -v
```

Expected: most tests fail — `RequiredTagRule` has no `scope` or `enforcement`, old rule types still exist.

- [ ] **Step 3: Rewrite `src/finowl/domain/guardrails.py`**

Replace the entire file contents:

```python
"""Pydantic models for the guardrails config file (.finowl/guardrails.yml)."""

import re
from typing import Annotated, List, Literal, Optional, Union
from pydantic import BaseModel, Field, field_validator, model_validator


class CostThreshold(BaseModel):
    name: str
    type: Literal["percentage", "absolute"]
    value: float = Field(gt=0)
    action: Literal["block", "warn"]


class CostGuardrailsConfig(BaseModel):
    currency: str = "EUR"
    thresholds: List[CostThreshold] = Field(min_length=1)


# ─── Governance rule models ───────────────────────────────────────────────────

Surface = Literal["job", "job_compute", "pipeline", "pipeline_compute", "warehouse"]


class RequiredTagRule(BaseModel):
    name: str
    type: Literal["required_tag"]
    action: Literal["block", "warn"]
    key: str
    scope: List[Surface]
    enforcement: Literal["unlimited", "fixed", "allowlist", "blocklist", "regex"] = "unlimited"
    value: Optional[str] = None
    allowed_values: Optional[List[str]] = None
    blocked_values: Optional[List[str]] = None
    pattern: Optional[str] = None

    @model_validator(mode="after")
    def _validate_enforcement(self) -> "RequiredTagRule":
        mode = self.enforcement
        if mode == "fixed" and not self.value:
            raise ValueError("enforcement='fixed' requires 'value'")
        if mode == "allowlist" and not self.allowed_values:
            raise ValueError("enforcement='allowlist' requires 'allowed_values'")
        if mode == "blocklist" and not self.blocked_values:
            raise ValueError("enforcement='blocklist' requires 'blocked_values'")
        if mode == "regex":
            if not self.pattern:
                raise ValueError("enforcement='regex' requires 'pattern'")
            try:
                re.compile(self.pattern)
            except re.error as e:
                raise ValueError(f"Invalid regex pattern '{self.pattern}': {e}") from e
        if mode != "fixed" and self.value is not None:
            raise ValueError("'value' is only valid for enforcement='fixed'")
        if mode != "allowlist" and self.allowed_values is not None:
            raise ValueError("'allowed_values' is only valid for enforcement='allowlist'")
        if mode != "blocklist" and self.blocked_values is not None:
            raise ValueError("'blocked_values' is only valid for enforcement='blocklist'")
        if mode != "regex" and self.pattern is not None:
            raise ValueError("'pattern' is only valid for enforcement='regex'")
        return self


class RequiredComputePolicyRule(BaseModel):
    name: str
    type: Literal["required_compute_policy"]
    action: Literal["block", "warn"]


class NamingConventionRule(BaseModel):
    name: str
    type: Literal["naming_convention"]
    action: Literal["block", "warn"]
    pattern: str
    max_length: Optional[int] = Field(default=None, gt=0)

    @field_validator("pattern")
    @classmethod
    def validate_pattern(cls, v: str) -> str:
        try:
            re.compile(v)
        except re.error as e:
            raise ValueError(f"Invalid regex pattern '{v}': {e}") from e
        return v


GovernanceRule = Annotated[
    Union[
        RequiredTagRule,
        NamingConventionRule,
        RequiredComputePolicyRule,
    ],
    Field(discriminator="type"),
]


class GovernanceConfig(BaseModel):
    rules: List[GovernanceRule] = Field(default_factory=list)


class GuardrailsConfig(BaseModel):
    version: str
    cost: CostGuardrailsConfig
    governance: GovernanceConfig = Field(default_factory=GovernanceConfig)
```

- [ ] **Step 4: Run tests to confirm they pass**

```bash
pytest tests/unit/test_guardrails.py -v
```

Expected: all tests pass.

- [ ] **Step 5: Run full suite to check no regressions**

```bash
pytest -x -q
```

Expected: all previously passing tests still pass.

- [ ] **Step 6: Commit**

```bash
git add src/finowl/domain/guardrails.py tests/unit/test_guardrails.py
git commit -m "feat: redesign RequiredTagRule with scope+enforcement, add RequiredComputePolicyRule, remove legacy compute rules"
```

---

### Task 3: Evaluator — RuleResult + required_tag per-surface dispatch

**Files:**
- Modify: `src/finowl/services/governance_evaluator.py`
- Modify: `tests/unit/test_governance_evaluator.py`

- [ ] **Step 1: Add evaluator tests to `tests/unit/test_governance_evaluator.py`**

Append to the existing file:

```python
# ─── Evaluator test helpers ───────────────────────────────────────────────────

from finowl.domain.guardrails import RequiredTagRule, RequiredComputePolicyRule, NamingConventionRule
from finowl.services.governance_evaluator import GovernanceEvaluator, RuleResult


def _resources(jobs=None, pipelines=None, warehouses=None):
    return BundleResources(
        jobs=jobs or {},
        pipelines=pipelines or {},
        warehouses=warehouses or {},
    )


def _job(name="j", tags=None, cluster_tags=None, policy_id=None):
    cluster = ClusterConfig(
        node_type_id="Standard_D4s_v3",
        custom_tags=cluster_tags or {},
        policy_id=policy_id,
    )
    return Job(
        name=name,
        tags=tags or {},
        job_clusters=[JobCluster(job_cluster_key="jc1", new_cluster=cluster)],
    )


def _pipeline(name="p", tags=None, cluster_tags=None, policy_id=None):
    cluster = PipelineClusterConfig(
        node_type_id="Standard_D4s_v3",
        custom_tags=cluster_tags or {},
        policy_id=policy_id,
    )
    return Pipeline(name=name, tags=tags or {}, clusters=[cluster])


def _warehouse(name="w", tags=None):
    return Warehouse(name=name, tags=tags or {}, cluster_size="Small")


def _tag_rule(scope, enforcement="unlimited", **kwargs):
    return RequiredTagRule(
        name="t", type="required_tag", action="block",
        key="team", scope=scope, enforcement=enforcement, **kwargs,
    )


# ─── RuleResult defaults ──────────────────────────────────────────────────────

class TestRuleResultDefaults:
    def test_scope_defaults_none(self):
        r = RuleResult(rule_name="t", rule_type="required_tag", action="block",
                       status="PASS", violated_resources=[], detail="")
        assert r.scope is None

    def test_info_resources_defaults_empty(self):
        r = RuleResult(rule_name="t", rule_type="required_tag", action="block",
                       status="PASS", violated_resources=[], detail="")
        assert r.info_resources == []


# ─── Required tag — surfaces ──────────────────────────────────────────────────

class TestRequiredTagSurfaces:
    def test_job_surface_pass(self):
        rule = _tag_rule(["job"])
        result = GovernanceEvaluator().evaluate([rule], _resources(jobs={"j": _job(tags={"team": "x"})}))
        assert result.rule_results[0].status == "PASS"
        assert result.rule_results[0].scope == "job"

    def test_job_surface_fail_missing_tag(self):
        rule = _tag_rule(["job"])
        result = GovernanceEvaluator().evaluate([rule], _resources(jobs={"j": _job(tags={})}))
        assert result.rule_results[0].status == "FAIL"
        assert "job:j" in result.rule_results[0].violated_resources[0]

    def test_job_compute_surface_pass(self):
        rule = _tag_rule(["job_compute"])
        result = GovernanceEvaluator().evaluate(
            [rule], _resources(jobs={"j": _job(cluster_tags={"team": "x"})})
        )
        assert result.rule_results[0].status == "PASS"
        assert result.rule_results[0].scope == "job_compute"

    def test_job_compute_surface_fail(self):
        rule = _tag_rule(["job_compute"])
        result = GovernanceEvaluator().evaluate(
            [rule], _resources(jobs={"j": _job(cluster_tags={})})
        )
        assert result.rule_results[0].status == "FAIL"

    def test_pipeline_surface_pass(self):
        rule = _tag_rule(["pipeline"])
        result = GovernanceEvaluator().evaluate(
            [rule], _resources(pipelines={"p": _pipeline(tags={"team": "x"})})
        )
        assert result.rule_results[0].status == "PASS"
        assert result.rule_results[0].scope == "pipeline"

    def test_pipeline_surface_fail(self):
        rule = _tag_rule(["pipeline"])
        result = GovernanceEvaluator().evaluate(
            [rule], _resources(pipelines={"p": _pipeline(tags={})})
        )
        assert result.rule_results[0].status == "FAIL"

    def test_pipeline_compute_surface_pass(self):
        rule = _tag_rule(["pipeline_compute"])
        result = GovernanceEvaluator().evaluate(
            [rule], _resources(pipelines={"p": _pipeline(cluster_tags={"team": "x"})})
        )
        assert result.rule_results[0].status == "PASS"

    def test_pipeline_compute_surface_fail(self):
        rule = _tag_rule(["pipeline_compute"])
        result = GovernanceEvaluator().evaluate(
            [rule], _resources(pipelines={"p": _pipeline(cluster_tags={})})
        )
        assert result.rule_results[0].status == "FAIL"

    def test_warehouse_surface_pass(self):
        rule = _tag_rule(["warehouse"])
        result = GovernanceEvaluator().evaluate(
            [rule], _resources(warehouses={"w": _warehouse(tags={"team": "x"})})
        )
        assert result.rule_results[0].status == "PASS"

    def test_warehouse_surface_fail(self):
        rule = _tag_rule(["warehouse"])
        result = GovernanceEvaluator().evaluate(
            [rule], _resources(warehouses={"w": _warehouse(tags={})})
        )
        assert result.rule_results[0].status == "FAIL"

    def test_multi_scope_produces_one_result_per_surface(self):
        rule = _tag_rule(["job", "warehouse"])
        result = GovernanceEvaluator().evaluate([rule], _resources(
            jobs={"j": _job(tags={"team": "x"})},
            warehouses={"w": _warehouse(tags={})},
        ))
        assert len(result.rule_results) == 2
        scopes = {r.scope for r in result.rule_results}
        assert scopes == {"job", "warehouse"}
        job_r = next(r for r in result.rule_results if r.scope == "job")
        wh_r = next(r for r in result.rule_results if r.scope == "warehouse")
        assert job_r.status == "PASS"
        assert wh_r.status == "FAIL"

    def test_passed_false_when_block_surface_has_violations(self):
        rule = _tag_rule(["job"])
        result = GovernanceEvaluator().evaluate([rule], _resources(jobs={"j": _job(tags={})}))
        assert not result.passed

    def test_warn_action_does_not_set_passed_false(self):
        rule = RequiredTagRule(name="t", type="required_tag", action="warn",
                               key="team", scope=["job"], enforcement="unlimited")
        result = GovernanceEvaluator().evaluate([rule], _resources(jobs={"j": _job(tags={})}))
        assert result.passed
        assert result.rule_results[0].status == "WARN"

    def test_info_resources_empty_for_tag_rule(self):
        rule = _tag_rule(["job"])
        result = GovernanceEvaluator().evaluate([rule], _resources(jobs={"j": _job(tags={"team": "x"})}))
        assert result.rule_results[0].info_resources == []


# ─── Required tag — enforcement modes ────────────────────────────────────────

class TestTagEnforcement:
    def _rule(self, enforcement, **kwargs):
        return RequiredTagRule(name="t", type="required_tag", action="block",
                               key="env", scope=["job"], enforcement=enforcement, **kwargs)

    def test_unlimited_any_value_passes(self):
        r = GovernanceEvaluator().evaluate(
            [self._rule("unlimited")], _resources(jobs={"j": _job(tags={"env": "anything"})})
        ).rule_results[0]
        assert r.status == "PASS"

    def test_unlimited_missing_key_fails(self):
        r = GovernanceEvaluator().evaluate(
            [self._rule("unlimited")], _resources(jobs={"j": _job(tags={})})
        ).rule_results[0]
        assert r.status == "FAIL"

    def test_fixed_matching_value_passes(self):
        r = GovernanceEvaluator().evaluate(
            [self._rule("fixed", value="prod")],
            _resources(jobs={"j": _job(tags={"env": "prod"})})
        ).rule_results[0]
        assert r.status == "PASS"

    def test_fixed_wrong_value_fails(self):
        r = GovernanceEvaluator().evaluate(
            [self._rule("fixed", value="prod")],
            _resources(jobs={"j": _job(tags={"env": "staging"})})
        ).rule_results[0]
        assert r.status == "FAIL"

    def test_allowlist_matching_value_passes(self):
        r = GovernanceEvaluator().evaluate(
            [self._rule("allowlist", allowed_values=["dev", "staging"])],
            _resources(jobs={"j": _job(tags={"env": "dev"})})
        ).rule_results[0]
        assert r.status == "PASS"

    def test_allowlist_non_matching_fails(self):
        r = GovernanceEvaluator().evaluate(
            [self._rule("allowlist", allowed_values=["dev", "staging"])],
            _resources(jobs={"j": _job(tags={"env": "prod"})})
        ).rule_results[0]
        assert r.status == "FAIL"

    def test_blocklist_non_blocked_passes(self):
        r = GovernanceEvaluator().evaluate(
            [self._rule("blocklist", blocked_values=["prod", "production"])],
            _resources(jobs={"j": _job(tags={"env": "staging"})})
        ).rule_results[0]
        assert r.status == "PASS"

    def test_blocklist_blocked_value_fails(self):
        r = GovernanceEvaluator().evaluate(
            [self._rule("blocklist", blocked_values=["prod", "production"])],
            _resources(jobs={"j": _job(tags={"env": "prod"})})
        ).rule_results[0]
        assert r.status == "FAIL"

    def test_regex_matching_value_passes(self):
        r = GovernanceEvaluator().evaluate(
            [self._rule("regex", pattern="^CC-[0-9]{4}$")],
            _resources(jobs={"j": _job(tags={"env": "CC-1234"})})
        ).rule_results[0]
        assert r.status == "PASS"

    def test_regex_non_matching_fails(self):
        r = GovernanceEvaluator().evaluate(
            [self._rule("regex", pattern="^CC-[0-9]{4}$")],
            _resources(jobs={"j": _job(tags={"env": "INVALID"})})
        ).rule_results[0]
        assert r.status == "FAIL"
```

- [ ] **Step 2: Run tests to confirm they fail**

```bash
pytest tests/unit/test_governance_evaluator.py -v -k "not TestModelFields"
```

Expected: failures — `RuleResult` has no `scope` or `info_resources`, `GovernanceEvaluator` still uses old `_check_required_tag`.

- [ ] **Step 3: Rewrite `src/finowl/services/governance_evaluator.py`**

Replace the entire file:

```python
"""Evaluate governance rules against a parsed bundle.

Pure business logic — no CLI code, no Rich output.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from finowl.domain.guardrails import (
    GovernanceRule,
    NamingConventionRule,
    RequiredComputePolicyRule,
    RequiredTagRule,
)
from finowl.domain.models import BundleResources, ClusterConfig, PipelineClusterConfig


@dataclass
class RuleResult:
    rule_name: str
    rule_type: str
    action: str        # "block" | "warn"
    status: str        # "PASS" | "WARN" | "FAIL"
    violated_resources: List[str]
    detail: str
    scope: Optional[str] = None
    info_resources: List[str] = field(default_factory=list)


@dataclass
class GovernanceResult:
    rule_results: List[RuleResult]
    passed: bool       # False if any block-action rule has violations


class GovernanceEvaluator:
    """Evaluate a list of governance rules against parsed bundle resources."""

    def evaluate(
        self,
        rules: List[GovernanceRule],
        resources: BundleResources,
    ) -> GovernanceResult:
        rule_results: List[RuleResult] = []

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
                violated = self._dispatch(rule, resources)
                status = "PASS" if not violated else ("FAIL" if rule.action == "block" else "WARN")
                rule_results.append(RuleResult(
                    rule_name=rule.name,
                    rule_type=rule.type,
                    action=rule.action,
                    status=status,
                    violated_resources=violated,
                    detail=self._detail(rule, violated),
                ))

        passed = not any(r.status == "FAIL" for r in rule_results)
        return GovernanceResult(rule_results=rule_results, passed=passed)

    # ── Dispatch ──────────────────────────────────────────────────────────────

    def _dispatch(self, rule: GovernanceRule, resources: BundleResources) -> List[str]:
        if isinstance(rule, NamingConventionRule):
            return self._check_naming_convention(rule, resources)
        return []

    # ── Required tag — per surface ────────────────────────────────────────────

    def _check_surface(
        self, rule: RequiredTagRule, surface: str, resources: BundleResources
    ) -> List[str]:
        if surface == "job":
            return [
                f"job:{j.name}"
                for j in resources.jobs.values()
                if not _tag_passes(rule, j.tags)
            ]
        if surface == "job_compute":
            return [
                f"job:{j.name} (cluster)"
                for j in resources.jobs.values()
                for c in _job_clusters(j)
                if not _tag_passes(rule, c.custom_tags)
            ]
        if surface == "pipeline":
            return [
                f"pipeline:{p.name}"
                for p in resources.pipelines.values()
                if not _tag_passes(rule, p.tags)
            ]
        if surface == "pipeline_compute":
            return [
                f"pipeline:{p.name} (cluster)"
                for p in resources.pipelines.values()
                for c in p.clusters
                if not _tag_passes(rule, c.custom_tags)
            ]
        if surface == "warehouse":
            return [
                f"warehouse:{w.name}"
                for w in resources.warehouses.values()
                if not _tag_passes(rule, w.tags)
            ]
        return []

    # ── Naming convention ────────────────────────────────────────────────────

    def _check_naming_convention(
        self, rule: NamingConventionRule, resources: BundleResources
    ) -> List[str]:
        violated: List[str] = []
        compiled = re.compile(rule.pattern)

        for job in resources.jobs.values():
            reasons = _naming_violations(job.name, compiled, rule.max_length)
            if reasons:
                violated.append(f"job:{job.name} ({'; '.join(reasons)})")

        for pipeline in resources.pipelines.values():
            reasons = _naming_violations(pipeline.name, compiled, rule.max_length)
            if reasons:
                violated.append(f"pipeline:{pipeline.name} ({'; '.join(reasons)})")

        for warehouse in resources.warehouses.values():
            reasons = _naming_violations(warehouse.name, compiled, rule.max_length)
            if reasons:
                violated.append(f"warehouse:{warehouse.name} ({'; '.join(reasons)})")

        return violated

    # ── Detail messages ───────────────────────────────────────────────────────

    def _detail(self, rule: GovernanceRule, violated: List[str]) -> str:
        if not violated:
            return ""
        if isinstance(rule, RequiredTagRule):
            if rule.enforcement == "unlimited":
                return f"required tag '{rule.key}' missing"
            if rule.enforcement == "fixed":
                return f"required tag '{rule.key}' (fixed: '{rule.value}')"
            if rule.enforcement == "allowlist":
                return f"required tag '{rule.key}' (allowlist: {rule.allowed_values})"
            if rule.enforcement == "blocklist":
                return f"required tag '{rule.key}' (blocklist: {rule.blocked_values})"
            if rule.enforcement == "regex":
                return f"required tag '{rule.key}' (regex: '{rule.pattern}')"
        if isinstance(rule, NamingConventionRule):
            msg = f"name must match pattern '{rule.pattern}'"
            if rule.max_length:
                msg += f" and be ≤{rule.max_length} chars"
            return msg
        return ""


# ── Helpers ───────────────────────────────────────────────────────────────────

def _job_clusters(job) -> List[ClusterConfig]:
    clusters: List[ClusterConfig] = []
    for jc in job.job_clusters:
        clusters.append(jc.new_cluster)
    for task in job.tasks:
        if task.new_cluster is not None:
            clusters.append(task.new_cluster)
    return clusters


def _tag_passes(rule: RequiredTagRule, tags: dict) -> bool:
    if rule.key not in tags:
        return False
    val = tags[rule.key]
    if rule.enforcement == "unlimited":
        return True
    if rule.enforcement == "fixed":
        return val == rule.value
    if rule.enforcement == "allowlist":
        return val in rule.allowed_values
    if rule.enforcement == "blocklist":
        return val not in rule.blocked_values
    if rule.enforcement == "regex":
        return bool(re.fullmatch(rule.pattern, val))
    return True


def _naming_violations(name: str, pattern: re.Pattern, max_length: int | None) -> List[str]:
    reasons = []
    if not pattern.fullmatch(name):
        reasons.append("does not match pattern")
    if max_length is not None and len(name) > max_length:
        reasons.append(f"length {len(name)} > {max_length}")
    return reasons
```

- [ ] **Step 4: Run tests to confirm they pass**

```bash
pytest tests/unit/test_governance_evaluator.py -v
```

Expected: all tests in `TestModelFields`, `TestRuleResultDefaults`, `TestRequiredTagSurfaces`, `TestTagEnforcement` pass.

- [ ] **Step 5: Run full suite**

```bash
pytest -x -q
```

Expected: all previously passing tests still pass.

- [ ] **Step 6: Commit**

```bash
git add src/finowl/services/governance_evaluator.py tests/unit/test_governance_evaluator.py
git commit -m "feat: refactor governance evaluator — per-surface tag dispatch, enforcement modes, RuleResult.scope"
```

---

### Task 4: Evaluator — required_compute_policy

**Files:**
- Modify: `src/finowl/services/governance_evaluator.py`
- Modify: `tests/unit/test_governance_evaluator.py`

- [ ] **Step 1: Add compute policy tests to `tests/unit/test_governance_evaluator.py`**

Append to the file:

```python
# ─── Required compute policy ──────────────────────────────────────────────────

class TestRequiredComputePolicy:
    def _rule(self, action="block"):
        return RequiredComputePolicyRule(name="t", type="required_compute_policy", action=action)

    def test_job_cluster_with_policy_passes(self):
        result = GovernanceEvaluator().evaluate(
            [self._rule()],
            _resources(jobs={"j": _job(policy_id="policy-abc")}),
        )
        assert result.rule_results[0].status == "PASS"

    def test_job_cluster_with_policy_appears_in_info_resources(self):
        result = GovernanceEvaluator().evaluate(
            [self._rule()],
            _resources(jobs={"j": _job(policy_id="policy-abc")}),
        )
        assert any("policy-abc" in r for r in result.rule_results[0].info_resources)

    def test_job_cluster_without_policy_fails(self):
        result = GovernanceEvaluator().evaluate(
            [self._rule()],
            _resources(jobs={"j": _job(policy_id=None)}),
        )
        assert result.rule_results[0].status == "FAIL"

    def test_job_cluster_without_policy_in_violated_resources(self):
        result = GovernanceEvaluator().evaluate(
            [self._rule()],
            _resources(jobs={"j": _job(policy_id=None)}),
        )
        assert any("no policy" in r for r in result.rule_results[0].violated_resources)

    def test_pipeline_cluster_with_policy_in_info(self):
        result = GovernanceEvaluator().evaluate(
            [self._rule()],
            _resources(pipelines={"p": _pipeline(policy_id="policy-xyz")}),
        )
        assert any("policy-xyz" in r for r in result.rule_results[0].info_resources)

    def test_pipeline_cluster_without_policy_in_violated(self):
        result = GovernanceEvaluator().evaluate(
            [self._rule()],
            _resources(pipelines={"p": _pipeline(policy_id=None)}),
        )
        assert any("no policy" in r for r in result.rule_results[0].violated_resources)

    def test_mixed_compliant_and_violating_split_correctly(self):
        result = GovernanceEvaluator().evaluate(
            [self._rule()],
            _resources(
                jobs={"j1": _job("j1", policy_id="p1"), "j2": _job("j2", policy_id=None)},
            ),
        )
        rr = result.rule_results[0]
        assert len(rr.info_resources) == 1
        assert len(rr.violated_resources) == 1

    def test_warn_action_does_not_block(self):
        result = GovernanceEvaluator().evaluate(
            [self._rule(action="warn")],
            _resources(jobs={"j": _job(policy_id=None)}),
        )
        assert result.rule_results[0].status == "WARN"
        assert result.passed

    def test_scope_is_none_for_compute_policy_rule(self):
        result = GovernanceEvaluator().evaluate(
            [self._rule()],
            _resources(jobs={"j": _job(policy_id="p1")}),
        )
        assert result.rule_results[0].scope is None

    def test_info_resources_empty_for_tag_rule(self):
        rule = _tag_rule(["job"])
        result = GovernanceEvaluator().evaluate(
            [rule],
            _resources(jobs={"j": _job(tags={"team": "x"})}),
        )
        assert result.rule_results[0].info_resources == []
```

- [ ] **Step 2: Run tests to confirm they fail**

```bash
pytest tests/unit/test_governance_evaluator.py::TestRequiredComputePolicy -v
```

Expected: failures — `GovernanceEvaluator` has no `_check_compute_policy`, `RequiredComputePolicyRule` falls through to `_dispatch` returning `[]`.

- [ ] **Step 3: Add compute policy handling to `src/finowl/services/governance_evaluator.py`**

In `evaluate()`, insert `elif isinstance(rule, RequiredComputePolicyRule):` **before** the `else` branch:

```python
            elif isinstance(rule, RequiredComputePolicyRule):
                violated, info = self._check_compute_policy(rule, resources)
                status = "PASS" if not violated else ("FAIL" if rule.action == "block" else "WARN")
                rule_results.append(RuleResult(
                    rule_name=rule.name,
                    rule_type=rule.type,
                    action=rule.action,
                    status=status,
                    violated_resources=violated,
                    detail="compute clusters must have a policy attached",
                    info_resources=info,
                ))
```

Add `_check_compute_policy` method after `_check_naming_convention`:

```python
    def _check_compute_policy(
        self, rule: RequiredComputePolicyRule, resources: BundleResources
    ) -> Tuple[List[str], List[str]]:
        violated: List[str] = []
        info: List[str] = []

        for job in resources.jobs.values():
            for cluster in _job_clusters(job):
                if cluster.policy_id:
                    info.append(f"job:{job.name} (cluster) → policy: {cluster.policy_id}")
                else:
                    violated.append(f"job:{job.name} (cluster) → no policy")

        for pipeline in resources.pipelines.values():
            for cluster in pipeline.clusters:
                if cluster.policy_id:
                    info.append(f"pipeline:{pipeline.name} (cluster) → policy: {cluster.policy_id}")
                else:
                    violated.append(f"pipeline:{pipeline.name} (cluster) → no policy")

        return violated, info
```

Also update the import at the top of `evaluate()` — `Tuple` is already imported via `from typing import List, Optional, Tuple`.

- [ ] **Step 4: Run tests to confirm they pass**

```bash
pytest tests/unit/test_governance_evaluator.py -v
```

Expected: all tests pass.

- [ ] **Step 5: Run full suite**

```bash
pytest -x -q
```

Expected: all tests pass.

- [ ] **Step 6: Commit**

```bash
git add src/finowl/services/governance_evaluator.py tests/unit/test_governance_evaluator.py
git commit -m "feat: add required_compute_policy evaluator — policy_id audit output per cluster"
```

---

### Task 5: Update `.finowl/guardrails.yml`

**Files:**
- Modify: `.finowl/guardrails.yml`

- [ ] **Step 1: Replace the file contents**

```yaml
version: "1.0"
cost:
  currency: EUR
  thresholds:
    - name: absolute-monthly-increase
      type: absolute
      value: 500
      action: block

    - name: percentage-increase
      type: percentage
      value: 20
      action: warn

governance:
  rules:
    - name: team-tag-required
      type: required_tag
      action: block
      scope: [job, job_compute, pipeline, pipeline_compute, warehouse]
      key: "team"
      enforcement: allowlist
      allowed_values: ["data-engineering", "ml", "platform", "analytics"]

    - name: environment-tag-required
      type: required_tag
      action: warn
      scope: [job, job_compute, pipeline, pipeline_compute, warehouse]
      key: "environment"
      enforcement: unlimited

    - name: compute-policy-required
      type: required_compute_policy
      action: block

    - name: resource-naming-convention
      type: naming_convention
      action: warn
      pattern: "^[A-Za-z][A-Za-z0-9 _\\-]*$"
      max_length: 128
```

- [ ] **Step 2: Verify the file loads without error**

```bash
python -c "
from pathlib import Path
from finowl.ingestion.guardrails_reader import load_guardrails
cfg = load_guardrails(Path('.finowl/guardrails.yml'))
print('OK — rules loaded:', len(cfg.governance.rules))
"
```

Expected output: `OK — rules loaded: 4`

- [ ] **Step 3: Commit**

```bash
git add .finowl/guardrails.yml
git commit -m "chore: migrate guardrails.yml to new rule format (scope, enforcement, compute policy)"
```

---

### Task 6: Update reader tests for new and removed rule types

**Files:**
- Modify: `tests/unit/test_guardrails_reader.py`

- [ ] **Step 1: Add tests to `tests/unit/test_guardrails_reader.py`**

Append to the existing file:

```python
import textwrap


class TestGovernanceRuleLoading:
    def test_required_tag_with_scope_and_enforcement_loads(self, tmp_path):
        yaml_content = textwrap.dedent("""\
            version: "1.0"
            cost:
              thresholds:
                - name: t
                  type: absolute
                  value: 100
                  action: block
            governance:
              rules:
                - name: team-tag
                  type: required_tag
                  action: block
                  scope: [job, warehouse]
                  key: "team"
                  enforcement: allowlist
                  allowed_values: ["data-engineering", "ml"]
        """)
        p = tmp_path / "guardrails.yml"
        p.write_text(yaml_content)
        config = load_guardrails(p)
        assert len(config.governance.rules) == 1
        rule = config.governance.rules[0]
        assert rule.scope == ["job", "warehouse"]
        assert rule.enforcement == "allowlist"
        assert rule.allowed_values == ["data-engineering", "ml"]

    def test_required_compute_policy_loads(self, tmp_path):
        yaml_content = textwrap.dedent("""\
            version: "1.0"
            cost:
              thresholds:
                - name: t
                  type: absolute
                  value: 100
                  action: block
            governance:
              rules:
                - name: policy-check
                  type: required_compute_policy
                  action: block
        """)
        p = tmp_path / "guardrails.yml"
        p.write_text(yaml_content)
        config = load_guardrails(p)
        assert len(config.governance.rules) == 1
        assert config.governance.rules[0].type == "required_compute_policy"

    def test_required_tag_without_scope_raises(self, tmp_path):
        yaml_content = textwrap.dedent("""\
            version: "1.0"
            cost:
              thresholds:
                - name: t
                  type: absolute
                  value: 100
                  action: block
            governance:
              rules:
                - name: bad-rule
                  type: required_tag
                  action: block
                  key: "team"
                  enforcement: unlimited
        """)
        p = tmp_path / "guardrails.yml"
        p.write_text(yaml_content)
        from finowl.domain.exceptions import GuardrailsConfigError
        with pytest.raises(GuardrailsConfigError, match="Schema error"):
            load_guardrails(p)

    def test_max_workers_type_raises(self, tmp_path):
        yaml_content = textwrap.dedent("""\
            version: "1.0"
            cost:
              thresholds:
                - name: t
                  type: absolute
                  value: 100
                  action: block
            governance:
              rules:
                - name: old-rule
                  type: max_workers
                  action: block
                  value: 10
        """)
        p = tmp_path / "guardrails.yml"
        p.write_text(yaml_content)
        from finowl.domain.exceptions import GuardrailsConfigError
        with pytest.raises(GuardrailsConfigError, match="Schema error"):
            load_guardrails(p)

    def test_allowed_node_types_raises(self, tmp_path):
        yaml_content = textwrap.dedent("""\
            version: "1.0"
            cost:
              thresholds:
                - name: t
                  type: absolute
                  value: 100
                  action: block
            governance:
              rules:
                - name: old-rule
                  type: allowed_node_types
                  action: warn
                  values: ["Standard_D4s_v3"]
        """)
        p = tmp_path / "guardrails.yml"
        p.write_text(yaml_content)
        from finowl.domain.exceptions import GuardrailsConfigError
        with pytest.raises(GuardrailsConfigError, match="Schema error"):
            load_guardrails(p)

    def test_spot_policy_raises(self, tmp_path):
        yaml_content = textwrap.dedent("""\
            version: "1.0"
            cost:
              thresholds:
                - name: t
                  type: absolute
                  value: 100
                  action: block
            governance:
              rules:
                - name: old-rule
                  type: spot_policy
                  action: warn
                  allowed_types: ["SPOT_AZURE"]
        """)
        p = tmp_path / "guardrails.yml"
        p.write_text(yaml_content)
        from finowl.domain.exceptions import GuardrailsConfigError
        with pytest.raises(GuardrailsConfigError, match="Schema error"):
            load_guardrails(p)
```

- [ ] **Step 2: Run new tests to confirm they pass**

```bash
pytest tests/unit/test_guardrails_reader.py -v
```

Expected: all tests pass — old rule types rejected, new types load correctly.

- [ ] **Step 3: Run full suite**

```bash
pytest -x -q
```

Expected: all tests pass.

- [ ] **Step 4: Commit**

```bash
git add tests/unit/test_guardrails_reader.py
git commit -m "test: add reader tests for new governance rule types and removed legacy types"
```
