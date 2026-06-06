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


# ─── Naming convention ────────────────────────────────────────────────────────

class TestNamingConvention:
    def _rule(self, scope, pattern=r"^[a-z_]+$", action="block", max_length=None):
        return NamingConventionRule(
            name="t", type="naming_convention", action=action,
            scope=scope, pattern=pattern, max_length=max_length,
        )

    def test_job_scope_matching_name_passes(self):
        rule = self._rule(["job"])
        result = GovernanceEvaluator().evaluate([rule], _resources(jobs={"j": _job("valid_name")}))
        assert result.rule_results[0].status == "PASS"
        assert result.rule_results[0].scope == "job"

    def test_job_scope_non_matching_name_fails(self):
        rule = self._rule(["job"])
        result = GovernanceEvaluator().evaluate([rule], _resources(jobs={"j": _job("Invalid Name!")}))
        assert result.rule_results[0].status == "FAIL"
        assert any("job:Invalid Name!" in r for r in result.rule_results[0].violated_resources)

    def test_pipeline_scope_matching_name_passes(self):
        rule = self._rule(["pipeline"])
        result = GovernanceEvaluator().evaluate([rule], _resources(pipelines={"p": _pipeline("valid_pipe")}))
        assert result.rule_results[0].status == "PASS"
        assert result.rule_results[0].scope == "pipeline"

    def test_pipeline_scope_non_matching_name_fails(self):
        rule = self._rule(["pipeline"])
        result = GovernanceEvaluator().evaluate([rule], _resources(pipelines={"p": _pipeline("Bad Pipeline")}))
        assert result.rule_results[0].status == "FAIL"

    def test_warehouse_scope_matching_name_passes(self):
        rule = self._rule(["warehouse"])
        result = GovernanceEvaluator().evaluate([rule], _resources(warehouses={"w": _warehouse("valid_wh")}))
        assert result.rule_results[0].status == "PASS"
        assert result.rule_results[0].scope == "warehouse"

    def test_warehouse_scope_non_matching_name_fails(self):
        rule = self._rule(["warehouse"])
        result = GovernanceEvaluator().evaluate([rule], _resources(warehouses={"w": _warehouse("Bad WH!")}))
        assert result.rule_results[0].status == "FAIL"

    def test_job_scope_does_not_check_pipelines(self):
        rule = self._rule(["job"])
        result = GovernanceEvaluator().evaluate(
            [rule],
            _resources(jobs={"j": _job("good")}, pipelines={"p": _pipeline("Bad Pipeline")}),
        )
        assert result.rule_results[0].status == "PASS"

    def test_multi_scope_produces_one_result_per_surface(self):
        rule = self._rule(["job", "pipeline"])
        result = GovernanceEvaluator().evaluate(
            [rule],
            _resources(jobs={"j": _job("good")}, pipelines={"p": _pipeline("Bad Pipeline")}),
        )
        assert len(result.rule_results) == 2
        scopes = {r.scope for r in result.rule_results}
        assert scopes == {"job", "pipeline"}
        job_r = next(r for r in result.rule_results if r.scope == "job")
        pl_r = next(r for r in result.rule_results if r.scope == "pipeline")
        assert job_r.status == "PASS"
        assert pl_r.status == "FAIL"

    def test_max_length_violation_fails(self):
        rule = self._rule(["job"], pattern=r"^.+$", max_length=5)
        result = GovernanceEvaluator().evaluate([rule], _resources(jobs={"j": _job("toolongname")}))
        assert result.rule_results[0].status == "FAIL"
        assert any("length" in r for r in result.rule_results[0].violated_resources)

    def test_warn_action_does_not_block(self):
        rule = self._rule(["job"], action="warn")
        result = GovernanceEvaluator().evaluate([rule], _resources(jobs={"j": _job("Bad Name!")}))
        assert result.rule_results[0].status == "WARN"
        assert result.passed
