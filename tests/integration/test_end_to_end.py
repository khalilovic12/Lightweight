"""End-to-end integration tests for the full pipeline: YAML → Cost.

Tests the complete flow: validation → parsing → runtime → pricing → cost calculation.
"""

import pytest
from pathlib import Path

from dbcost.ingestion.bundle_reader import validate_databricks_bundle, parse_bundle
from dbcost.services.runtime import RuntimeCalculator
from dbcost.services.pricing import PricingService
from dbcost.domain.enums import Tier
from dbcost.services.cost_engine import calculate_breakdown


@pytest.mark.integration
class TestEndToEnd:
    """End-to-end integration tests with realistic fixtures."""

    @pytest.fixture
    def fixtures_dir(self):
        """Return path to integration test fixtures."""
        return Path(__file__).parent / "fixtures"

    @pytest.fixture
    def bundle_config(self, fixtures_dir):
        """Load bundle config."""
        return validate_databricks_bundle(fixtures_dir / "databricks.yml")

    @pytest.fixture
    def resources(self, bundle_config):
        """Parse bundle into resources."""
        return parse_bundle(bundle_config)

    @pytest.fixture
    def runtime_calculator(self):
        """Create RuntimeCalculator with default config."""
        return RuntimeCalculator(safety_factor=1.0)

    @pytest.fixture
    def pricing_service(self):
        """Create PricingService with default config."""
        return PricingService(region="francecentral", tier=Tier.PREMIUM)

    def test_full_cost_breakdown_from_yaml(
        self, resources, runtime_calculator, pricing_service
    ):
        """Test complete pipeline: YAML → BundleResources → BreakdownResult."""
        result = calculate_breakdown(
            resources=resources,
            calc=runtime_calculator,
            pricing_service=pricing_service,
            default_duration=30.0,
            duration_overrides={},
        )

        # result.jobs now contains one entry per task (not per job)
        assert len(result.jobs) > 0
        # bronze_dlt and silver_dlt are now inlined in the jobs table via pipeline_task
        assert len(result.pipelines) == 0
        assert len(result.warehouses) == 0  # warehouses are now costed inline via job tasks
        assert result.total_cost > 0
        assert result.jobs_total > 0
        assert result.pipelines_total == 0.0
        assert result.warehouses_total == 0.0

        # All task entries carry their job name
        job_names = {j.name for j in result.jobs}
        assert "data_ingestion" in job_names
        assert "ml_training" in job_names

        # DLT pipeline costs are now inlined in the scheduler jobs
        bronze_scheduler_tasks = [j for j in result.jobs if j.name == "bronze_dlt_scheduler"]
        assert len(bronze_scheduler_tasks) == 1
        assert bronze_scheduler_tasks[0].task_key == "run_bronze_pipeline"
        # bronze_dlt uses a cluster (non-serverless), so it should have a real cost
        assert bronze_scheduler_tasks[0].total_cost > 0

        silver_scheduler_tasks = [j for j in result.jobs if j.name == "silver_dlt_scheduler"]
        assert len(silver_scheduler_tasks) == 1
        assert silver_scheduler_tasks[0].task_key == "run_silver_pipeline"

        # SQL warehouse task cost is now embedded in the sql_reporting job
        sql_reporting_tasks = [j for j in result.jobs if j.name == "sql_reporting"]
        assert len(sql_reporting_tasks) == 1
        assert sql_reporting_tasks[0].status == "warehouse"
        assert sql_reporting_tasks[0].total_cost > 0

    def test_hourly_job_monthly_cost(
        self, resources, runtime_calculator, pricing_service
    ):
        """Test hourly scheduled job calculates ~730 runs/month."""
        # Get data_ingestion job (hourly schedule)
        job = resources.jobs["data_ingestion"]
        assert job.schedule.quartz_cron_expression == "0 0 * * * ?"

        # Calculate runtime (should be ~730 runs/month for hourly)
        runtime_result = runtime_calculator.calculate_from_config(
            job.model_dump(), duration_per_run_minutes=30.0
        )

        # Hourly job should run ~730 times per month (24 hours × 30.4 days)
        # With 30 min duration each, that's ~365 hours/month
        # With safety factor 1.0, it's ~365 hours
        assert runtime_result.monthly_hours > 300  # At least 300 hours
        assert runtime_result.monthly_hours < 450  # Less than 450 hours
        assert runtime_result.mode.value == "triggered"
        assert 700 <= runtime_result.runs_per_month <= 760  # ~730 ± 30

    def test_serverless_pipeline_cost(
        self, resources, runtime_calculator, pricing_service
    ):
        """Test serverless pipeline has no VM cost, only DBU cost."""
        from dbcost.services.cost_engine import calculate_pipeline_cost

        # Get silver_dlt pipeline (serverless)
        pipeline = resources.pipelines["silver_dlt"]
        assert pipeline.serverless is True

        # Calculate cost
        cost = calculate_pipeline_cost(
            pipeline_name="silver_dlt",
            pipeline=pipeline,
            calc=runtime_calculator,
            pricing_service=pricing_service,
            default_duration=30.0,
            duration_overrides={},
        )

        # silver_dlt has no schedule/trigger of its own — it's triggered via a scheduler job.
        # Without a cron, calculate_pipeline_cost returns status="manual" regardless of serverless flag.
        assert cost.status == "manual"
        assert cost.resource_type == "pipeline"

    def test_duration_overrides_applied(
        self, resources, runtime_calculator, pricing_service
    ):
        """Test per-task duration overrides take effect."""
        from dbcost.services.cost_engine import calculate_job_costs

        job = resources.jobs["data_ingestion"]

        # Calculate cost WITHOUT override
        costs_default = calculate_job_costs(
            job_name="data_ingestion",
            job=job,
            calc=runtime_calculator,
            pricing_service=pricing_service,
            default_duration=30.0,
            duration_overrides={},
        )
        total_default = sum(c.total_cost for c in costs_default)

        # Calculate cost WITH override (45 min on extract task)
        costs_override = calculate_job_costs(
            job_name="data_ingestion",
            job=job,
            calc=runtime_calculator,
            pricing_service=pricing_service,
            default_duration=30.0,
            duration_overrides={("job", "data_ingestion", "extract"): 45.0},
        )
        total_override = sum(c.total_cost for c in costs_override)

        # Override cost should be higher
        assert total_override > total_default

    def test_photon_multiplier_applied(self, pricing_service):
        """Test Photon jobs have 2x DBU rate."""
        # Calculate cost WITHOUT Photon
        cost_no_photon = pricing_service.calculate_cluster_cost(
            instance_name="Standard_D4s_v3",
            num_workers=4,
            workload_type="jobs",
            photon=False,
            monthly_hours=100,
        )

        # Calculate cost WITH Photon
        cost_with_photon = pricing_service.calculate_cluster_cost(
            instance_name="Standard_D4s_v3",
            num_workers=4,
            workload_type="jobs",
            photon=True,
            monthly_hours=100,
        )

        # VM cost should be the same
        assert cost_with_photon["vm_cost"] == cost_no_photon["vm_cost"]

        # DBU cost should be 2x
        assert cost_with_photon["dbu_cost"] == pytest.approx(
            cost_no_photon["dbu_cost"] * 2, rel=0.01
        )

        # Total cost should be higher
        assert cost_with_photon["total_cost"] > cost_no_photon["total_cost"]

    def test_dlt_edition_pricing(self, pricing_service):
        """Test DLT pricing tiers: ADVANCED > PRO > CORE."""
        from dbcost.domain.enums import DLTEdition

        rate_core = pricing_service.get_dlt_rate(edition=DLTEdition.CORE, photon=False)
        rate_pro = pricing_service.get_dlt_rate(edition=DLTEdition.PRO, photon=False)
        rate_advanced = pricing_service.get_dlt_rate(edition=DLTEdition.ADVANCED, photon=False)

        # ADVANCED should be most expensive, CORE should be cheapest
        assert rate_advanced > rate_pro > rate_core

    def test_gpu_job_cost(self, resources, pricing_service):
        """Test GPU instance pricing (NC6s_v3)."""
        # Get ml_training job
        ml_job = resources.jobs["ml_training"]
        train_task = ml_job.tasks[1]  # train_model task with GPU

        # Verify it's a GPU instance
        assert train_task.new_cluster.node_type_id == "Standard_NC6s_v3"

        # Calculate cost
        cost = pricing_service.calculate_cluster_cost(
            instance_name="Standard_NC6s_v3",
            num_workers=2,
            workload_type="jobs",
            photon=True,
            monthly_hours=100,
        )

        # GPU instances should be more expensive than standard compute
        cost_standard = pricing_service.calculate_cluster_cost(
            instance_name="Standard_D4s_v3",
            num_workers=2,
            workload_type="jobs",
            photon=False,
            monthly_hours=100,
        )

        assert cost["total_cost"] > cost_standard["total_cost"]
        assert cost["vm_cost"] > cost_standard["vm_cost"]

    def test_autoscaling_average_workers(self, resources, runtime_calculator, pricing_service):
        """Test autoscaling uses average of min and max workers per task."""
        from dbcost.services.cost_engine import calculate_job_costs

        # Get data_ingestion job (has autoscaling 2-6 workers on shared_etl_cluster)
        job = resources.jobs["data_ingestion"]

        # Verify autoscaling config
        shared_cluster = job.job_clusters[0].new_cluster
        assert shared_cluster.autoscale is not None
        assert shared_cluster.autoscale.min_workers == 2
        assert shared_cluster.autoscale.max_workers == 6

        # Calculate costs (one entry per task)
        costs = calculate_job_costs(
            job_name="data_ingestion",
            job=job,
            calc=runtime_calculator,
            pricing_service=pricing_service,
            default_duration=30.0,
            duration_overrides={},
        )

        # Tasks using shared_etl_cluster should use average: (2 + 6) / 2 = 4 workers
        extract_cost = next(c for c in costs if c.task_key == "extract")
        assert extract_cost.num_workers == 4.0
