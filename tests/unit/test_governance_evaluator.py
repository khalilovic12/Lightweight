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
