"""Unit tests for diff cluster-config change detection and reprompt helpers."""
import pytest
from dbcost.domain.models import ClusterConfig
from dbcost.ingestion.plan_parser import ClusterChange
from dbcost.cli.commands import _detect_cluster_config_changes


def _make_cluster(node_type: str, num_workers: int) -> ClusterConfig:
    return ClusterConfig(
        node_type_id=node_type,
        num_workers=num_workers,
        driver_node_type_id=None,
        autoscale=None,
        azure_attributes=None,
        enable_photon=False,
        runtime_engine=None,
        spark_version="14.3.x-scala2.12",
    )


def _make_update_change(
    resource_name: str,
    before_type: str,
    after_type: str,
    before_workers: int,
    after_workers: int,
) -> ClusterChange:
    return ClusterChange(
        resource_type="databricks_job",
        resource_name=resource_name,
        cluster_key="main",
        action="update",
        before=_make_cluster(before_type, before_workers),
        after=_make_cluster(after_type, after_workers),
    )


class TestDetectClusterConfigChanges:
    def test_instance_change_detected(self):
        changes = [_make_update_change("job_a", "Standard_D4s_v3", "Standard_D8s_v3", 4, 4)]
        result = _detect_cluster_config_changes(changes)
        assert "job_a" in result

    def test_worker_change_detected(self):
        changes = [_make_update_change("job_b", "Standard_D4s_v3", "Standard_D4s_v3", 2, 4)]
        result = _detect_cluster_config_changes(changes)
        assert "job_b" in result

    def test_no_change_not_detected(self):
        changes = [_make_update_change("job_c", "Standard_D4s_v3", "Standard_D4s_v3", 4, 4)]
        result = _detect_cluster_config_changes(changes)
        assert "job_c" not in result

    def test_create_action_excluded(self):
        change = ClusterChange(
            resource_type="databricks_job",
            resource_name="new_job",
            cluster_key="main",
            action="create",
            before=None,
            after=_make_cluster("Standard_D4s_v3", 4),
        )
        result = _detect_cluster_config_changes([change])
        assert "new_job" not in result

    def test_delete_action_excluded(self):
        change = ClusterChange(
            resource_type="databricks_job",
            resource_name="old_job",
            cluster_key="main",
            action="delete",
            before=_make_cluster("Standard_D4s_v3", 4),
            after=None,
        )
        result = _detect_cluster_config_changes([change])
        assert "old_job" not in result

    def test_returns_set(self):
        changes = [
            _make_update_change("job_x", "Standard_D4s_v3", "Standard_D8s_v3", 4, 4),
            _make_update_change("job_x", "Standard_D4s_v3", "Standard_D8s_v3", 4, 4),
        ]
        result = _detect_cluster_config_changes(changes)
        assert isinstance(result, set)
        assert len(result) == 1
