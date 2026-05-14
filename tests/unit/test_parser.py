"""Unit tests for bundle parser."""

import pytest
from pathlib import Path

from finowl.ingestion.bundle_reader import parse_bundle
from finowl.domain.exceptions import ValidationError


class TestParseBundle:
    """Unit tests for parse_bundle function using inline configurations."""

    def test_parse_jobs(self):
        """Test parsing job resources."""
        bundle_config = {
            "resources": {
                "jobs": {
                    "test_job": {
                        "name": "Test Job",
                        "schedule": {
                            "quartz_cron_expression": "0 0 2 * * ?",
                            "timezone_id": "Europe/Paris"
                        },
                        "tasks": [
                            {
                                "task_key": "main",
                                "new_cluster": {
                                    "node_type_id": "Standard_DS4_v2",
                                    "num_workers": 4
                                }
                            }
                        ]
                    }
                }
            }
        }

        resources = parse_bundle(bundle_config)

        assert len(resources.jobs) == 1
        assert "test_job" in resources.jobs
        job = resources.jobs["test_job"]
        assert job.name == "Test Job"
        assert job.schedule is not None
        assert job.schedule.quartz_cron_expression == "0 0 2 * * ?"
        assert len(job.tasks) == 1
        assert job.tasks[0].task_key == "main"
        assert job.tasks[0].new_cluster.node_type_id == "Standard_DS4_v2"

    def test_parse_warehouses(self):
        """Test parsing warehouse resources using the correct sql_warehouses key."""
        bundle_config = {
            "resources": {
                "sql_warehouses": {
                    "test_warehouse": {
                        "name": "Test Warehouse",
                        "cluster_size": "Medium",
                        "min_num_clusters": 1,
                        "max_num_clusters": 3,
                        "enable_serverless_compute": True
                    }
                }
            }
        }

        resources = parse_bundle(bundle_config)

        assert len(resources.warehouses) == 1
        assert "test_warehouse" in resources.warehouses
        warehouse = resources.warehouses["test_warehouse"]
        assert warehouse.name == "Test Warehouse"
        assert warehouse.cluster_size == "Medium"
        assert warehouse.enable_serverless_compute is True

    def test_parse_pipelines(self):
        """Test parsing pipeline resources."""
        bundle_config = {
            "resources": {
                "pipelines": {
                    "test_pipeline": {
                        "name": "Test Pipeline",
                        "storage": "/mnt/delta/test",
                        "configuration": {
                            "pipeline_type": "CONTINUOUS"
                        },
                        "clusters": [
                            {
                                "label": "default",
                                "node_type_id": "Standard_DS3_v2",
                                "num_workers": 4
                            }
                        ],
                        "libraries": []
                    }
                }
            }
        }

        resources = parse_bundle(bundle_config)

        assert len(resources.pipelines) == 1
        assert "test_pipeline" in resources.pipelines
        pipeline = resources.pipelines["test_pipeline"]
        assert pipeline.name == "Test Pipeline"
        assert pipeline.configuration["pipeline_type"] == "CONTINUOUS"
        assert len(pipeline.clusters) == 1

    def test_parse_autoscaling_cluster(self):
        """Test parsing cluster with autoscaling."""
        bundle_config = {
            "resources": {
                "jobs": {
                    "autoscale_job": {
                        "name": "Autoscale Job",
                        "tasks": [
                            {
                                "task_key": "main",
                                "new_cluster": {
                                    "node_type_id": "Standard_DS4_v2",
                                    "autoscale": {
                                        "min_workers": 2,
                                        "max_workers": 10
                                    }
                                }
                            }
                        ]
                    }
                }
            }
        }

        resources = parse_bundle(bundle_config)

        job = resources.jobs["autoscale_job"]
        cluster = job.tasks[0].new_cluster
        assert cluster.autoscale is not None
        assert cluster.autoscale.min_workers == 2
        assert cluster.autoscale.max_workers == 10

    def test_parse_spot_instance(self):
        """Test parsing cluster with spot instances."""
        bundle_config = {
            "resources": {
                "jobs": {
                    "spot_job": {
                        "name": "Spot Job",
                        "tasks": [
                            {
                                "task_key": "main",
                                "new_cluster": {
                                    "node_type_id": "Standard_DS4_v2",
                                    "num_workers": 4,
                                    "azure_attributes": {
                                        "availability": "SPOT_WITH_FALLBACK_AZURE",
                                        "spot_bid_max_price": -1
                                    },
                                    "enable_photon": True
                                }
                            }
                        ]
                    }
                }
            }
        }

        resources = parse_bundle(bundle_config)

        job = resources.jobs["spot_job"]
        cluster = job.tasks[0].new_cluster
        assert cluster.azure_attributes is not None
        assert cluster.azure_attributes.availability == "SPOT_WITH_FALLBACK_AZURE"
        assert cluster.enable_photon is True

    def test_parse_empty_resources(self):
        """Test parsing bundle with no resources."""
        bundle_config = {"resources": {}}

        resources = parse_bundle(bundle_config)

        assert len(resources.jobs) == 0
        assert len(resources.warehouses) == 0
        assert len(resources.pipelines) == 0

    def test_parse_missing_resources_key(self):
        """Test parsing bundle with missing resources key."""
        bundle_config = {"bundle": {"name": "test"}}

        resources = parse_bundle(bundle_config)

        assert len(resources.jobs) == 0
        assert len(resources.warehouses) == 0
        assert len(resources.pipelines) == 0

    def test_parse_disabled_task(self):
        """Test that disabled tasks are parsed correctly."""
        bundle_config = {
            "resources": {
                "jobs": {
                    "test_job": {
                        "name": "Test Job",
                        "tasks": [
                            {
                                "task_key": "task1",
                                "disabled": False,
                                "new_cluster": {
                                    "node_type_id": "Standard_D4s_v3",
                                    "num_workers": 2
                                }
                            },
                            {
                                "task_key": "task2",
                                "disabled": True,
                                "new_cluster": {
                                    "node_type_id": "Standard_D4s_v3",
                                    "num_workers": 2
                                }
                            }
                        ]
                    }
                }
            }
        }
        resources = parse_bundle(bundle_config)
        assert resources.jobs["test_job"].tasks[0].disabled is False
        assert resources.jobs["test_job"].tasks[1].disabled is True

    def test_parse_driver_node_type(self):
        """Test parsing cluster with separate driver node type."""
        bundle_config = {
            "resources": {
                "jobs": {
                    "test_job": {
                        "name": "Test Job",
                        "tasks": [{
                            "task_key": "main",
                            "new_cluster": {
                                "node_type_id": "Standard_D4s_v3",
                                "driver_node_type_id": "Standard_D16s_v3",
                                "num_workers": 4
                            }
                        }]
                    }
                }
            }
        }
        resources = parse_bundle(bundle_config)
        cluster = resources.jobs["test_job"].tasks[0].new_cluster
        assert cluster.node_type_id == "Standard_D4s_v3"
        assert cluster.driver_node_type_id == "Standard_D16s_v3"

    def test_parse_serverless_pipeline(self):
        """Test parsing serverless DLT pipeline."""
        bundle_config = {
            "resources": {
                "pipelines": {
                    "serverless_pipeline": {
                        "name": "Serverless Pipeline",
                        "serverless": True,
                        "photon": True,
                        "catalog": "main",
                        "schema": "default",
                        "libraries": [{"notebook": {"path": "/test"}}]
                    }
                }
            }
        }
        resources = parse_bundle(bundle_config)
        pipeline = resources.pipelines["serverless_pipeline"]
        assert pipeline.serverless is True
        assert len(pipeline.clusters) == 0  # No clusters for serverless

    def test_parse_sql_task_warehouse_id_promoted(self):
        """sql_task.warehouse_id must be promoted to task root for cost resolution."""
        bundle_config = {
            "resources": {
                "jobs": {
                    "reporting_job": {
                        "name": "Reporting Job",
                        "schedule": {
                            "quartz_cron_expression": "0 0 6 * * ?",
                            "timezone_id": "UTC"
                        },
                        "tasks": [
                            {
                                "task_key": "run_report",
                                "sql_task": {
                                    "warehouse_id": "wh-abc-123",
                                    "query": {"query_id": "some-query-id"}
                                }
                            }
                        ]
                    }
                }
            }
        }
        resources = parse_bundle(bundle_config)
        task = resources.jobs["reporting_job"].tasks[0]
        assert task.warehouse_id == "wh-abc-123"

    def test_parse_sql_warehouses_key(self):
        """Parser must read sql_warehouses (not warehouses) to match the bundle schema."""
        bundle_config = {
            "resources": {
                "sql_warehouses": {
                    "my_warehouse": {
                        "name": "My Warehouse",
                        "cluster_size": "X-Small",
                        "enable_serverless_compute": True
                    }
                }
            }
        }
        resources = parse_bundle(bundle_config)
        assert len(resources.warehouses) == 1
        assert resources.warehouses["my_warehouse"].cluster_size == "X-Small"
