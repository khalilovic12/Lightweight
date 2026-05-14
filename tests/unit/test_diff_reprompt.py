"""Unit tests for diff cluster-config change detection and reprompt helpers."""
import json
import pytest
from finowl.domain.models import ClusterConfig
from finowl.ingestion.plan_parser import ClusterChange, ResourceChange
from finowl.services.duration_cache import DurationCache
from finowl.cli.commands import _detect_cluster_config_changes, _reprompt_changed_resources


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


def _make_resource_change(resource_name: str, task_keys: list) -> ResourceChange:
    return ResourceChange(
        resource_type="databricks_job",
        resource_name=resource_name,
        action="update",
        is_continuous=False,
        cron_expression="0 0 * * * ?",
        task_keys=task_keys,
    )


class TestRepromptChangedResources:
    def test_reprompt_updates_cache_for_each_task(self, tmp_path):
        cache_path = tmp_path / "durations.json"
        cache_path.write_text(json.dumps({"job": {"my_job": {"task_a": 30.0, "task_b": 45.0}}}))
        cache = DurationCache(cache_path)

        cluster_changes = [
            _make_update_change("my_job", "Standard_D4s_v3", "Standard_D8s_v3", 4, 4)
        ]
        resource_changes = [_make_resource_change("my_job", ["task_a", "task_b"])]

        call_count = {"n": 0}

        def fake_prompt(label, rtype, schedule, old_duration=None):
            call_count["n"] += 1
            return 20.0

        _reprompt_changed_resources(
            changed_resource_names={"my_job"},
            cluster_changes=cluster_changes,
            resource_changes=resource_changes,
            cache=cache,
            prompt_fn=fake_prompt,
        )

        assert call_count["n"] == 2  # one per task
        assert cache.get("job", "my_job", "task_a") == 20.0
        assert cache.get("job", "my_job", "task_b") == 20.0

    def test_no_prompt_fn_skips_reprompt(self, tmp_path):
        cache_path = tmp_path / "durations.json"
        cache = DurationCache(cache_path)
        cache.set("job", "my_job", "task_a", 30.0)

        cluster_changes = [
            _make_update_change("my_job", "Standard_D4s_v3", "Standard_D8s_v3", 4, 4)
        ]
        resource_changes = [_make_resource_change("my_job", ["task_a"])]

        _reprompt_changed_resources(
            changed_resource_names={"my_job"},
            cluster_changes=cluster_changes,
            resource_changes=resource_changes,
            cache=cache,
            prompt_fn=None,
        )

        assert cache.get("job", "my_job", "task_a") == 30.0

    def test_returns_true_when_cache_mutated(self, tmp_path):
        cache = DurationCache(tmp_path / "durations.json")
        cluster_changes = [
            _make_update_change("job_x", "Standard_D4s_v3", "Standard_D8s_v3", 4, 4)
        ]
        resource_changes = [_make_resource_change("job_x", ["t1"])]

        dirty = _reprompt_changed_resources(
            changed_resource_names={"job_x"},
            cluster_changes=cluster_changes,
            resource_changes=resource_changes,
            cache=cache,
            prompt_fn=lambda label, rtype, schedule, old_duration=None: 15.0,
        )

        assert dirty is True

    def test_returns_false_when_no_prompt_fn(self, tmp_path):
        cache = DurationCache(tmp_path / "durations.json")
        dirty = _reprompt_changed_resources(
            changed_resource_names={"job_x"},
            cluster_changes=[],
            resource_changes=[],
            cache=cache,
            prompt_fn=None,
        )
        assert dirty is False

    def test_empty_changed_set_returns_false(self, tmp_path):
        cache = DurationCache(tmp_path / "durations.json")
        dirty = _reprompt_changed_resources(
            changed_resource_names=set(),
            cluster_changes=[],
            resource_changes=[],
            cache=cache,
            prompt_fn=lambda label, rtype, schedule, old_duration=None: 15.0,
        )
        assert dirty is False
