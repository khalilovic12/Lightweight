"""Unit tests for tf_parser.py — extract_cluster_changes()."""

import pytest
from dbcost.ingestion.plan_parser import extract_cluster_changes, ClusterChange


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
