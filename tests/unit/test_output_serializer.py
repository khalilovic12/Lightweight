"""Unit tests for output_serializer.serialize_diff_result."""

import json
import pytest

from finowl.services.diff_engine import ClusterCostDiff
from finowl.services.output_serializer import serialize_diff_result


def _make_diff(
    resource_name="etl_job",
    resource_type="databricks_job",
    cluster_key="job_cluster_0",
    action="update",
    instance_before="Standard_D4s_v3",
    instance_after="Standard_D8s_v3",
    workers_before=4.0,
    workers_after=8.0,
    autoscale_before=None,
    autoscale_after=None,
    photon_before=False,
    photon_after=True,
    pricing_model_before="pay_as_you_go",
    pricing_model_after="pay_as_you_go",
    monthly_hours=120.0,
    cost_before=None,
    cost_after=None,
    delta=0.0,
) -> ClusterCostDiff:
    if cost_before is None:
        cost_before = {"vm_cost": 600.0, "dbu_cost": 200.0, "total_cost": 800.0}
    if cost_after is None:
        cost_after = {"vm_cost": 720.0, "dbu_cost": 240.0, "total_cost": 960.0}
    delta = cost_after["total_cost"] - cost_before["total_cost"]
    return ClusterCostDiff(
        resource_type=resource_type,
        resource_name=resource_name,
        cluster_key=cluster_key,
        action=action,
        instance_before=instance_before,
        instance_after=instance_after,
        workers_before=workers_before,
        workers_after=workers_after,
        autoscale_before=autoscale_before,
        autoscale_after=autoscale_after,
        photon_before=photon_before,
        photon_after=photon_after,
        pricing_model_before=pricing_model_before,
        pricing_model_after=pricing_model_after,
        monthly_hours=monthly_hours,
        cost_before=cost_before,
        cost_after=cost_after,
        delta=delta,
    )


class TestSerializeDiffResult:
    def test_top_level_totals_single_resource(self):
        diff = _make_diff()
        result = serialize_diff_result([diff])
        assert result["cost_before"] == 800.0
        assert result["cost_after"] == 960.0
        assert result["delta"] == 160.0

    def test_single_resource_is_correctly_grouped(self):
        diff = _make_diff()
        result = serialize_diff_result([diff])
        assert len(result["resources"]) == 1
        resource = result["resources"][0]
        assert resource["resource_name"] == "etl_job"
        assert resource["resource_type"] == "databricks_job"
        assert resource["action"] == "update"
        assert resource["cost_before"] == 800.0
        assert resource["cost_after"] == 960.0
        assert resource["delta"] == 160.0

    def test_nested_cluster_fields(self):
        diff = _make_diff()
        cluster = serialize_diff_result([diff])["resources"][0]["clusters"][0]
        assert cluster["cluster_key"] == "job_cluster_0"
        assert cluster["action"] == "update"
        assert cluster["instance_before"] == "Standard_D4s_v3"
        assert cluster["instance_after"] == "Standard_D8s_v3"
        assert cluster["workers_before"] == 4.0
        assert cluster["workers_after"] == 8.0
        assert cluster["photon_before"] is False
        assert cluster["photon_after"] is True
        assert cluster["monthly_hours"] == 120.0
        assert cluster["cost_before"] == 800.0
        assert cluster["cost_after"] == 960.0
        assert cluster["delta"] == 160.0

    def test_two_clusters_same_resource_are_grouped(self):
        diff1 = _make_diff(cluster_key="job_cluster_0")
        diff2 = _make_diff(cluster_key="job_cluster_1")
        result = serialize_diff_result([diff1, diff2])
        assert len(result["resources"]) == 1
        assert len(result["resources"][0]["clusters"]) == 2
        assert result["cost_before"] == 1600.0
        assert result["cost_after"] == 1920.0

    def test_two_different_resources(self):
        diff1 = _make_diff(resource_name="job_a")
        diff2 = _make_diff(resource_name="job_b")
        result = serialize_diff_result([diff1, diff2])
        assert len(result["resources"]) == 2
        assert result["delta"] == 320.0

    def test_create_action_wins_over_update(self):
        diff_update = _make_diff(cluster_key="c0", action="update")
        diff_create = _make_diff(cluster_key="c1", action="create")
        result = serialize_diff_result([diff_update, diff_create])
        assert result["resources"][0]["action"] == "create"

    def test_delete_action_when_no_create(self):
        diff = _make_diff(action="delete", cost_after={"vm_cost": 0, "dbu_cost": 0, "total_cost": 0})
        result = serialize_diff_result([diff])
        assert result["resources"][0]["action"] == "delete"

    def test_autoscale_tuple_serializes_as_list(self):
        diff = _make_diff(autoscale_before=(2, 8), autoscale_after=(4, 16))
        cluster = serialize_diff_result([diff])["resources"][0]["clusters"][0]
        assert cluster["autoscale_before"] == [2, 8]
        assert cluster["autoscale_after"] == [4, 16]

    def test_none_cost_before_treated_as_zero(self):
        diff = _make_diff()
        diff.cost_before = None
        diff.delta = diff.cost_after["total_cost"]
        result = serialize_diff_result([diff])
        assert result["cost_before"] == 0.0
        cluster = result["resources"][0]["clusters"][0]
        assert cluster["cost_before"] is None

    def test_result_is_json_serializable(self):
        diffs = [_make_diff(), _make_diff(resource_name="pipeline_a", resource_type="databricks_pipeline")]
        payload = serialize_diff_result(diffs)
        raw = json.dumps(payload)
        parsed = json.loads(raw)
        assert "cost_before" in parsed
        assert "resources" in parsed

    def test_empty_diffs_returns_zeros(self):
        result = serialize_diff_result([])
        assert result == {"cost_before": 0.0, "cost_after": 0.0, "delta": 0.0, "resources": []}
