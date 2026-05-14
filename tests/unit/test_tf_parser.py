"""Unit tests for tf_parser.py — extract_cluster_changes() and extract_resource_changes()."""

import pytest
from finowl.ingestion.plan_parser import (
    extract_cluster_changes,
    extract_resource_changes,
    ClusterChange,
)


# ─── Fixtures ─────────────────────────────────────────────────────────────────

TF_PLAN_JOB_UPDATE = {
    "resource_changes": [
        {
            "type": "databricks_job",
            "name": "test_bundle_plan_job",
            "change": {
                "actions": ["update"],
                "before": {
                    "job_cluster": [
                        {
                            "job_cluster_key": "main_cluster",
                            "new_cluster": [
                                {
                                    "node_type_id": "Standard_D4s_v3",
                                    "num_workers": 2,
                                    "autoscale": [],
                                    "azure_attributes": [],
                                    "enable_photon": False,
                                    "runtime_engine": None,
                                    "driver_node_type_id": None,
                                    "spark_version": "14.3.x-scala2.12",
                                }
                            ],
                        }
                    ]
                },
                "after": {
                    "job_cluster": [
                        {
                            "job_cluster_key": "main_cluster",
                            "new_cluster": [
                                {
                                    "node_type_id": "Standard_D4s_v3",
                                    "num_workers": None,
                                    "autoscale": [{"min_workers": 2, "max_workers": 4}],
                                    "azure_attributes": [],
                                    "enable_photon": False,
                                    "runtime_engine": None,
                                    "driver_node_type_id": None,
                                    "spark_version": "14.3.x-scala2.12",
                                }
                            ],
                        }
                    ]
                },
            },
        }
    ]
}


class TestExtractClusterChanges:
    def test_update_returns_one_cluster_change(self):
        changes = extract_cluster_changes(TF_PLAN_JOB_UPDATE)
        assert len(changes) == 1

    def test_cluster_change_fields(self):
        c = extract_cluster_changes(TF_PLAN_JOB_UPDATE)[0]
        assert c.resource_type == "databricks_job"
        assert c.resource_name == "test_bundle_plan_job"
        assert c.cluster_key == "main_cluster"
        assert c.action == "update"
        assert c.before is not None
        assert c.after is not None

    def test_before_has_fixed_workers(self):
        c = extract_cluster_changes(TF_PLAN_JOB_UPDATE)[0]
        assert c.before.num_workers == 2
        assert c.before.autoscale is None

    def test_after_has_autoscale(self):
        c = extract_cluster_changes(TF_PLAN_JOB_UPDATE)[0]
        assert c.after.num_workers is None
        assert c.after.autoscale is not None
        assert c.after.autoscale.min_workers == 2
        assert c.after.autoscale.max_workers == 4

    def test_noop_action_is_skipped(self):
        plan = {
            "resource_changes": [
                {
                    "type": "databricks_job",
                    "name": "unchanged_job",
                    "change": {"actions": ["no-op"], "before": {}, "after": {}},
                }
            ]
        }
        assert extract_cluster_changes(plan) == []

    def test_non_databricks_resource_is_skipped(self):
        plan = {
            "resource_changes": [
                {
                    "type": "azurerm_resource_group",
                    "name": "rg",
                    "change": {"actions": ["update"], "before": {}, "after": {}},
                }
            ]
        }
        assert extract_cluster_changes(plan) == []

    def test_empty_plan_returns_empty_list(self):
        assert extract_cluster_changes({}) == []
        assert extract_cluster_changes({"resource_changes": []}) == []

    def test_create_action_before_is_none(self):
        plan = {
            "resource_changes": [
                {
                    "type": "databricks_job",
                    "name": "new_job",
                    "change": {
                        "actions": ["create"],
                        "before": None,
                        "after": {
                            "job_cluster": [
                                {
                                    "job_cluster_key": "k",
                                    "new_cluster": [
                                        {
                                            "node_type_id": "Standard_D4s_v3",
                                            "num_workers": 2,
                                            "autoscale": [],
                                        }
                                    ],
                                }
                            ]
                        },
                    },
                }
            ]
        }
        changes = extract_cluster_changes(plan)
        assert len(changes) == 1
        assert changes[0].action == "create"
        assert changes[0].before is None
        assert changes[0].after is not None

    def test_delete_action_after_is_none(self):
        plan = {
            "resource_changes": [
                {
                    "type": "databricks_job",
                    "name": "old_job",
                    "change": {
                        "actions": ["delete"],
                        "before": {
                            "job_cluster": [
                                {
                                    "job_cluster_key": "k",
                                    "new_cluster": [
                                        {
                                            "node_type_id": "Standard_D4s_v3",
                                            "num_workers": 2,
                                            "autoscale": [],
                                        }
                                    ],
                                }
                            ]
                        },
                        "after": None,
                    },
                }
            ]
        }
        changes = extract_cluster_changes(plan)
        assert len(changes) == 1
        assert changes[0].action == "delete"
        assert changes[0].before is not None
        assert changes[0].after is None

    def test_replacement_action_treated_as_update(self):
        plan = {
            "resource_changes": [
                {
                    "type": "databricks_job",
                    "name": "job",
                    "change": {
                        "actions": ["delete", "create"],
                        "before": {
                            "job_cluster": [
                                {
                                    "job_cluster_key": "k",
                                    "new_cluster": [{"node_type_id": "Standard_D4s_v3", "num_workers": 2, "autoscale": []}],
                                }
                            ]
                        },
                        "after": {
                            "job_cluster": [
                                {
                                    "job_cluster_key": "k",
                                    "new_cluster": [{"node_type_id": "Standard_D8s_v3", "num_workers": 4, "autoscale": []}],
                                }
                            ]
                        },
                    },
                }
            ]
        }
        changes = extract_cluster_changes(plan)
        assert len(changes) == 1
        assert changes[0].action == "update"

    def test_pipeline_resource_extracts_cluster(self):
        plan = {
            "resource_changes": [
                {
                    "type": "databricks_pipeline",
                    "name": "my_pipeline",
                    "change": {
                        "actions": ["update"],
                        "before": {
                            "cluster": [
                                {
                                    "label": "default",
                                    "node_type_id": "Standard_D4s_v3",
                                    "num_workers": 2,
                                    "autoscale": [],
                                }
                            ],
                            "edition": "PRO",
                        },
                        "after": {
                            "cluster": [
                                {
                                    "label": "default",
                                    "node_type_id": "Standard_D4s_v3",
                                    "num_workers": 4,
                                    "autoscale": [],
                                }
                            ],
                            "edition": "PRO",
                        },
                    },
                }
            ]
        }
        changes = extract_cluster_changes(plan)
        assert len(changes) == 1
        assert changes[0].resource_type == "databricks_pipeline"
        assert changes[0].cluster_key == "default"
        assert changes[0].pipeline_edition == "PRO"

    def test_multiple_job_clusters_produces_multiple_changes(self):
        plan = {
            "resource_changes": [
                {
                    "type": "databricks_job",
                    "name": "multi_job",
                    "change": {
                        "actions": ["update"],
                        "before": {
                            "job_cluster": [
                                {
                                    "job_cluster_key": "cluster_a",
                                    "new_cluster": [{"node_type_id": "Standard_D4s_v3", "num_workers": 2, "autoscale": []}],
                                },
                                {
                                    "job_cluster_key": "cluster_b",
                                    "new_cluster": [{"node_type_id": "Standard_D4s_v3", "num_workers": 4, "autoscale": []}],
                                },
                            ]
                        },
                        "after": {
                            "job_cluster": [
                                {
                                    "job_cluster_key": "cluster_a",
                                    "new_cluster": [{"node_type_id": "Standard_D4s_v3", "num_workers": 4, "autoscale": []}],
                                },
                                {
                                    "job_cluster_key": "cluster_b",
                                    "new_cluster": [{"node_type_id": "Standard_D4s_v3", "num_workers": 4, "autoscale": []}],
                                },
                            ]
                        },
                    },
                }
            ]
        }
        changes = extract_cluster_changes(plan)
        assert len(changes) == 2
        keys = {c.cluster_key for c in changes}
        assert keys == {"cluster_a", "cluster_b"}

    def test_pipeline_photon_propagated_to_cluster(self):
        """Pipeline-level photon:true must propagate to cluster enable_photon."""
        plan = {
            "resource_changes": [
                {
                    "type": "databricks_pipeline",
                    "name": "photon_pipe",
                    "change": {
                        "actions": ["update"],
                        "before": {
                            "photon": True,
                            "cluster": [{"label": "default", "node_type_id": "Standard_D4s_v3", "num_workers": 2, "autoscale": []}],
                            "edition": "PRO",
                        },
                        "after": {
                            "photon": True,
                            "cluster": [{"label": "default", "node_type_id": "Standard_D4s_v3", "num_workers": 2, "autoscale": []}],
                            "edition": "PRO",
                        },
                    },
                }
            ]
        }
        changes = extract_cluster_changes(plan)
        assert len(changes) == 1
        assert changes[0].before.enable_photon is True
        assert changes[0].after.enable_photon is True

    def test_pipeline_photon_false_does_not_set_enable_photon(self):
        """Pipeline-level photon:false must NOT set enable_photon on the cluster."""
        plan = {
            "resource_changes": [
                {
                    "type": "databricks_pipeline",
                    "name": "no_photon_pipe",
                    "change": {
                        "actions": ["update"],
                        "before": {
                            "photon": False,
                            "cluster": [{"label": "default", "node_type_id": "Standard_D4s_v3", "num_workers": 2, "autoscale": []}],
                            "edition": "PRO",
                        },
                        "after": {
                            "photon": False,
                            "cluster": [{"label": "default", "node_type_id": "Standard_D4s_v3", "num_workers": 2, "autoscale": []}],
                            "edition": "PRO",
                        },
                    },
                }
            ]
        }
        changes = extract_cluster_changes(plan)
        assert len(changes) == 1
        assert changes[0].before.enable_photon is False
        assert changes[0].after.enable_photon is False

    def test_pipeline_photon_toggle_reflects_in_before_after(self):
        """Toggling photon from True (before) to False (after) must be visible in ClusterChange."""
        plan = {
            "resource_changes": [
                {
                    "type": "databricks_pipeline",
                    "name": "toggle_pipe",
                    "change": {
                        "actions": ["update"],
                        "before": {
                            "photon": True,
                            "cluster": [{"label": "default", "node_type_id": "Standard_D4s_v3", "num_workers": 2, "autoscale": []}],
                            "edition": "PRO",
                        },
                        "after": {
                            "photon": False,
                            "cluster": [{"label": "default", "node_type_id": "Standard_D4s_v3", "num_workers": 2, "autoscale": []}],
                            "edition": "PRO",
                        },
                    },
                }
            ]
        }
        changes = extract_cluster_changes(plan)
        assert len(changes) == 1
        assert changes[0].before.enable_photon is True
        assert changes[0].after.enable_photon is False


# ─── extract_resource_changes: continuous pipelines ───────────────────────────

def _make_pipeline_tf_plan(resource_name: str, continuous, action: str = "update"):
    """Build a minimal TF plan dict for a databricks_pipeline."""
    after = {"continuous": continuous, "cluster": [], "edition": "PRO"}
    before = {"continuous": False, "cluster": [], "edition": "PRO"}
    return {
        "resource_changes": [
            {
                "type": "databricks_pipeline",
                "name": resource_name,
                "change": {
                    "actions": [action],
                    "before": before if action != "create" else None,
                    "after": after if action != "delete" else None,
                },
            }
        ]
    }


class TestExtractResourceChangesContinuousPipeline:
    def test_continuous_true_sets_is_continuous(self):
        plan = _make_pipeline_tf_plan("bronze_pipeline", continuous=True)
        changes = extract_resource_changes(plan)
        assert len(changes) == 1
        assert changes[0].is_continuous is True

    def test_continuous_false_is_not_continuous(self):
        plan = _make_pipeline_tf_plan("etl_pipeline", continuous=False)
        changes = extract_resource_changes(plan)
        assert len(changes) == 1
        assert changes[0].is_continuous is False

    def test_continuous_absent_is_not_continuous(self):
        """Missing continuous key in TF JSON → not continuous (no schedule → 0h guard)."""
        plan = {
            "resource_changes": [
                {
                    "type": "databricks_pipeline",
                    "name": "no_flag_pipeline",
                    "change": {
                        "actions": ["update"],
                        "before": {"cluster": [], "edition": "PRO"},
                        "after": {"cluster": [], "edition": "PRO"},
                    },
                }
            ]
        }
        changes = extract_resource_changes(plan)
        assert len(changes) == 1
        assert changes[0].is_continuous is False

    def test_continuous_create_action_is_continuous(self):
        plan = _make_pipeline_tf_plan("new_pipeline", continuous=True, action="create")
        changes = extract_resource_changes(plan)
        assert changes[0].is_continuous is True
        assert changes[0].action == "create"
