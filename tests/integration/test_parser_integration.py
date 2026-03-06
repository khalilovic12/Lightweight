"""Integration tests for bundle parser with realistic fixtures."""

import pytest
from pathlib import Path

from dbcost.ingestion.bundle_reader import parse_bundle, validate_databricks_bundle
from dbcost.services.pricing import PricingService
from dbcost.domain.enums import Tier


@pytest.mark.integration
class TestParserIntegration:
    """Integration tests with realistic bundle files."""

    def test_parse_real_bundle(self):
        """Test parsing the realistic production-like bundle file."""
        fixtures_dir = Path(__file__).parent / "fixtures"
        bundle_config = validate_databricks_bundle(fixtures_dir / "databricks.yml")

        resources = parse_bundle(bundle_config)

        # Validate jobs parsed correctly — fixture has 7 jobs
        assert len(resources.jobs) == 7
        assert "data_ingestion" in resources.jobs
        assert "ml_training" in resources.jobs
        assert "sql_reporting" in resources.jobs
        assert "serverless_etl" in resources.jobs
        assert "streaming_monitor" in resources.jobs
        assert "bronze_dlt_scheduler" in resources.jobs
        assert "silver_dlt_scheduler" in resources.jobs

        # Check data_ingestion job details
        data_ingestion = resources.jobs["data_ingestion"]
        assert data_ingestion.name == "Hourly Data Ingestion Pipeline"
        assert data_ingestion.schedule is not None
        assert data_ingestion.schedule.quartz_cron_expression == "0 0 * * * ?"
        assert len(data_ingestion.tasks) == 3
        assert data_ingestion.tasks[0].task_key == "extract"
        assert data_ingestion.tasks[1].task_key == "transform"
        assert data_ingestion.tasks[2].task_key == "load_heavy"

        # Check ml_training job details
        ml_training = resources.jobs["ml_training"]
        assert ml_training.name == "Daily ML Model Training"
        assert ml_training.schedule.quartz_cron_expression == "0 0 2 * * ?"
        assert len(ml_training.tasks) == 2
        assert ml_training.tasks[0].task_key == "prepare_features"
        assert ml_training.tasks[1].task_key == "train_model"

        # Validate pipelines parsed correctly
        assert len(resources.pipelines) == 2
        assert "bronze_dlt" in resources.pipelines
        assert "silver_dlt" in resources.pipelines

        # Check bronze_dlt pipeline details
        bronze_dlt = resources.pipelines["bronze_dlt"]
        assert bronze_dlt.name == "Bronze DLT Pipeline"
        assert bronze_dlt.edition == "ADVANCED"
        assert bronze_dlt.photon is True
        assert bronze_dlt.continuous is False
        assert len(bronze_dlt.clusters) == 1
        assert bronze_dlt.clusters[0].driver_node_type_id == "Standard_D4s_v3"

        # Check silver_dlt pipeline details
        silver_dlt = resources.pipelines["silver_dlt"]
        assert silver_dlt.name == "Silver DLT Pipeline"
        assert silver_dlt.edition == "pro"
        assert silver_dlt.serverless is True
        assert len(silver_dlt.clusters) == 0  # Serverless has no clusters

        # Validate warehouses parsed correctly (bundle uses sql_warehouses key)
        assert len(resources.warehouses) == 1
        assert "analytics_warehouse" in resources.warehouses

        # Check warehouse details — matches fixture: X-Small serverless
        analytics_wh = resources.warehouses["analytics_warehouse"]
        assert analytics_wh.name == "Analytics SQL Warehouse (Serverless XS)"
        assert analytics_wh.cluster_size == "X-Small"
        assert analytics_wh.enable_serverless_compute is True

        # sql_reporting task must have warehouse_id promoted from sql_task
        sql_job = resources.jobs["sql_reporting"]
        assert len(sql_job.tasks) == 1
        assert sql_job.tasks[0].warehouse_id is not None

    def test_parse_multi_task_shared_cluster(self):
        """Test parsing multi-task job with shared job_cluster."""
        fixtures_dir = Path(__file__).parent / "fixtures"
        bundle_config = validate_databricks_bundle(fixtures_dir / "databricks.yml")
        resources = parse_bundle(bundle_config)

        # Get data_ingestion job
        job = resources.jobs["data_ingestion"]

        # Verify job_clusters defined
        assert len(job.job_clusters) == 1
        assert job.job_clusters[0].job_cluster_key == "shared_etl_cluster"

        # Verify first two tasks use shared cluster
        assert job.tasks[0].job_cluster_key == "shared_etl_cluster"
        assert job.tasks[0].new_cluster is None
        assert job.tasks[1].job_cluster_key == "shared_etl_cluster"
        assert job.tasks[1].new_cluster is None

        # Verify third task uses override cluster (new_cluster)
        assert job.tasks[2].job_cluster_key is None
        assert job.tasks[2].new_cluster is not None
        assert job.tasks[2].new_cluster.node_type_id == "Standard_E8s_v3"
        assert job.tasks[2].new_cluster.num_workers == 4

        # Verify shared cluster configuration
        # Note: Photon is set via runtime_engine: "PHOTON" in the fixture, not enable_photon flag
        shared_cluster = job.job_clusters[0].new_cluster
        assert shared_cluster.node_type_id == "Standard_D4s_v3"
        assert shared_cluster.autoscale is not None
        assert shared_cluster.autoscale.min_workers == 2
        assert shared_cluster.autoscale.max_workers == 6
        assert shared_cluster.runtime_engine == "PHOTON"

    def test_parse_gpu_ml_job(self):
        """Test parsing GPU ML job with GPU node type and Photon."""
        fixtures_dir = Path(__file__).parent / "fixtures"
        bundle_config = validate_databricks_bundle(fixtures_dir / "databricks.yml")
        resources = parse_bundle(bundle_config)

        # Get ml_training job
        ml_job = resources.jobs["ml_training"]

        # Check preparation task (standard CPU)
        prep_task = ml_job.tasks[0]
        assert prep_task.task_key == "prepare_features"
        assert prep_task.new_cluster.node_type_id == "Standard_D4s_v3"
        assert prep_task.new_cluster.num_workers == 2

        # Check training task (GPU)
        train_task = ml_job.tasks[1]
        assert train_task.task_key == "train_model"
        assert train_task.new_cluster.node_type_id == "Standard_NC6s_v3"  # GPU instance
        assert train_task.new_cluster.num_workers == 2
        assert train_task.new_cluster.runtime_engine == "PHOTON"
        assert train_task.new_cluster.spark_conf is not None
        assert "spark.task.resource.gpu.amount" in train_task.new_cluster.spark_conf

    def test_driver_node_cost_calculation(self):
        """Test that driver node is priced separately when specified."""
        from dbcost.services.pricing import PricingService
        from dbcost.domain.enums import Tier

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
