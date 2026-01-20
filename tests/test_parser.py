"""Tests for bundle parser."""

import pytest
from pathlib import Path

from dbcost.parser import parse_bundle
from dbcost.validation import validate_inputs
from dbcost.exceptions import ValidationError


class TestParseBundle:
    """Tests for parse_bundle function."""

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
        """Test parsing warehouse resources."""
        bundle_config = {
            "resources": {
                "warehouses": {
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


class TestParserIntegration:
    """Integration tests with real bundle files."""

    def test_parse_real_bundle(self):
        """Test parsing the actual test bundle file."""
        tests_dir = Path(__file__).parent
        bundle_config, _ = validate_inputs(tests_dir)

        resources = parse_bundle(bundle_config)

        # Validate jobs parsed correctly
        assert len(resources.jobs) == 2
        assert "daily_etl_job" in resources.jobs
        assert "weekly_report_job" in resources.jobs

        # Check daily job details
        daily_job = resources.jobs["daily_etl_job"]
        assert daily_job.name == "Daily ETL Pipeline"
        assert daily_job.schedule is not None
        assert len(daily_job.tasks) == 1
        assert daily_job.tasks[0].new_cluster.enable_photon is True

        # Validate warehouses parsed correctly
        assert len(resources.warehouses) == 2
        assert "analytics_warehouse" in resources.warehouses
        assert "bi_warehouse" in resources.warehouses

        # Check warehouse details
        analytics_wh = resources.warehouses["analytics_warehouse"]
        assert analytics_wh.enable_serverless_compute is True

        # Validate pipelines parsed correctly
        assert len(resources.pipelines) == 2
        assert "customer_data_pipeline" in resources.pipelines
        assert "events_pipeline" in resources.pipelines

        # Check pipeline details
        customer_pl = resources.pipelines["customer_data_pipeline"]
        assert customer_pl.configuration["pipeline_type"] == "CONTINUOUS"

    def test_print_parsed_bundle(self):
        """Temporary test to print parsed bundle output."""
        tests_dir = Path(__file__).parent
        bundle_config, _ = validate_inputs(tests_dir)

        resources = parse_bundle(bundle_config)

        print("\n" + "="*60)
        print("PARSED BUNDLE RESOURCES")
        print("="*60)

        print(f"\n📊 JOBS ({len(resources.jobs)}):")
        for job_key, job in resources.jobs.items():
            print(f"  - {job_key}: {job.name}")
            if job.schedule:
                print(f"    Schedule: {job.schedule.quartz_cron_expression}")
            for task in job.tasks:
                if task.new_cluster:
                    print(f"    Cluster: {task.new_cluster.node_type_id}")
                    if task.new_cluster.autoscale:
                        print(f"      Autoscale: {task.new_cluster.autoscale.min_workers}-{task.new_cluster.autoscale.max_workers} workers")
                    elif task.new_cluster.num_workers:
                        print(f"      Workers: {task.new_cluster.num_workers}")
                    if task.new_cluster.azure_attributes:
                        print(f"      Spot: {task.new_cluster.azure_attributes.availability}")
                    if task.new_cluster.enable_photon:
                        print(f"      Photon: enabled")

        print(f"\n💻 WAREHOUSES ({len(resources.warehouses)}):")
        for wh_key, wh in resources.warehouses.items():
            print(f"  - {wh_key}: {wh.name}")
            print(f"    Size: {wh.cluster_size}")
            print(f"    Clusters: {wh.min_num_clusters}-{wh.max_num_clusters}")
            print(f"    Serverless: {wh.enable_serverless_compute}")

        print(f"\n🔄 PIPELINES ({len(resources.pipelines)}):")
        for pl_key, pl in resources.pipelines.items():
            print(f"  - {pl_key}: {pl.name}")
            print(f"    Type: {pl.configuration.get('pipeline_type', 'N/A')}")
            if pl.trigger and pl.trigger.cron:
                print(f"    Trigger: {pl.trigger.cron.get('quartz_cron_schedule', 'N/A')}")
            for cluster in pl.clusters:
                print(f"    Cluster: {cluster.node_type_id}")
                if cluster.autoscale:
                    print(f"      Autoscale: {cluster.autoscale.min_workers}-{cluster.autoscale.max_workers} workers")
                elif cluster.num_workers:
                    print(f"      Workers: {cluster.num_workers}")

        print("\n" + "="*60)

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

    def test_driver_node_cost_calculation(self):
        """Test that driver node is priced separately when specified."""
        from dbcost.pricing import PricingService, Tier

        pricing = PricingService(region="francecentral", tier=Tier.PREMIUM)

        # Same driver and worker type
        cost_same = pricing.calculate_cluster_cost(
            instance_name="Standard_D4s_v3",
            num_workers=4,
            workload_type="jobs"
        )

        # Different driver type (larger)
        cost_diff = pricing.calculate_cluster_cost(
            instance_name="Standard_D4s_v3",
            num_workers=4,
            workload_type="jobs",
            driver_node_type="Standard_D16s_v3"
        )

        # Different driver should cost more
        assert cost_diff["total_cost"] > cost_same["total_cost"]
        # Verify driver node type is in breakdown
        assert cost_diff["breakdown"]["driver_node_type"] == "Standard_D16s_v3"
        assert cost_same["breakdown"]["driver_node_type"] == "Standard_D4s_v3"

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
