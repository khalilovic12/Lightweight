"""Tests for cost calculation engine."""

import pytest

from dbcost.services.cost_engine import (
    ResourceCost, BreakdownResult,
    is_serverless_job, is_serverless_pipeline,
    resolve_task_cluster, resolve_warehouse_from_ref,
    extract_worker_count,
    detect_photon_job, detect_photon_pipeline,
    resolve_dlt_edition, calculate_monthly_hours,
    calculate_job_costs, calculate_pipeline_cost,
    calculate_warehouse_cost, calculate_breakdown,
)
from dbcost.domain.models import (
    Job, Pipeline, Warehouse, BundleResources,
    ClusterConfig, JobCluster, TaskConfig, PipelineClusterConfig,
    AutoscaleConfig, ScheduleConfig,
)
from dbcost.services.runtime import RuntimeCalculator
from dbcost.services.pricing import PricingService
from dbcost.domain.enums import Tier, DLTEdition


# ─── Fixtures ─────────────────────────────────────────────────────────────────

@pytest.fixture
def calc():
    return RuntimeCalculator(safety_factor=1.0)


@pytest.fixture
def pricing():
    return PricingService(region="francecentral", tier=Tier.PREMIUM)


def make_job(tasks=None, job_clusters=None, schedule=None, continuous=None):
    """Helper to build a Job model."""
    return Job(
        name="test_job",
        tasks=tasks or [],
        job_clusters=job_clusters or [],
        schedule=schedule,
        continuous=continuous,
    )


def make_task(new_cluster=None, job_cluster_key=None, existing_cluster_id=None,
              warehouse_id=None, disabled=False):
    """Helper to build a TaskConfig."""
    return TaskConfig(
        task_key="task1",
        new_cluster=new_cluster,
        job_cluster_key=job_cluster_key,
        existing_cluster_id=existing_cluster_id,
        warehouse_id=warehouse_id,
        disabled=disabled,
    )


def make_cluster(node_type_id="Standard_D4s_v3", num_workers=4, autoscale=None,
                 enable_photon=False, spark_conf=None, driver_node_type_id=None):
    """Helper to build a ClusterConfig."""
    return ClusterConfig(
        node_type_id=node_type_id,
        num_workers=num_workers,
        autoscale=autoscale,
        enable_photon=enable_photon,
        spark_conf=spark_conf or {},
        driver_node_type_id=driver_node_type_id,
    )


def make_pipeline_cluster(node_type_id="Standard_D4s_v3", num_workers=4,
                          autoscale=None, enable_photon=False):
    """Helper to build a PipelineClusterConfig."""
    return PipelineClusterConfig(
        label="default",
        node_type_id=node_type_id,
        num_workers=num_workers,
        autoscale=autoscale,
        enable_photon=enable_photon,
    )


# ─── Serverless Detection ────────────────────────────────────────────────────

class TestIsServerlessJob:
    def test_no_tasks(self):
        job = make_job(tasks=[])
        assert is_serverless_job(job) is True

    def test_all_tasks_serverless(self):
        task = make_task()  # no cluster config at all
        job = make_job(tasks=[task])
        assert is_serverless_job(job) is True

    def test_task_with_new_cluster(self):
        cluster = make_cluster()
        task = make_task(new_cluster=cluster)
        job = make_job(tasks=[task])
        assert is_serverless_job(job) is False

    def test_task_with_job_cluster_key(self):
        task = make_task(job_cluster_key="ml_cluster")
        job = make_job(tasks=[task])
        assert is_serverless_job(job) is False

    def test_task_with_existing_cluster_id(self):
        task = make_task(existing_cluster_id="abc-123")
        job = make_job(tasks=[task])
        assert is_serverless_job(job) is False

    def test_task_with_pipeline_task_is_not_serverless(self):
        """A task that triggers a DLT pipeline is NOT serverless compute."""
        task = TaskConfig(task_key="run_pipeline",
                          pipeline_task={"pipeline_id": "${resources.pipelines.my_dlt.id}"})
        job = make_job(tasks=[task])
        assert is_serverless_job(job) is False


class TestIsServerlessPipeline:
    def test_serverless_flag_true(self):
        pipeline = Pipeline(name="p", serverless=True)
        assert is_serverless_pipeline(pipeline) is True

    def test_serverless_in_configuration(self):
        pipeline = Pipeline(name="p", configuration={"serverless": True})
        assert is_serverless_pipeline(pipeline) is True

    def test_no_clusters(self):
        pipeline = Pipeline(name="p", clusters=[])
        assert is_serverless_pipeline(pipeline) is True

    def test_with_clusters(self):
        cluster = make_pipeline_cluster()
        pipeline = Pipeline(name="p", clusters=[cluster], serverless=False)
        assert is_serverless_pipeline(pipeline) is False


# ─── Cluster Resolution ──────────────────────────────────────────────────────

class TestResolveTaskCluster:
    def test_inline_cluster(self):
        cluster = make_cluster()
        task = make_task(new_cluster=cluster)
        resolved, status = resolve_task_cluster(task, [])
        assert resolved is cluster
        assert status is None

    def test_job_cluster_key_found(self):
        cluster = make_cluster()
        jc = JobCluster(job_cluster_key="ml", new_cluster=cluster)
        task = make_task(job_cluster_key="ml")
        resolved, status = resolve_task_cluster(task, [jc])
        assert resolved is cluster
        assert status is None

    def test_job_cluster_key_not_found(self):
        task = make_task(job_cluster_key="nonexistent")
        resolved, status = resolve_task_cluster(task, [])
        assert resolved is None
        assert status == "invalid"

    def test_existing_cluster_id(self):
        task = make_task(existing_cluster_id="abc-123")
        resolved, status = resolve_task_cluster(task, [])
        assert resolved is None
        assert status == "existing"

    def test_warehouse_id(self):
        task = make_task(warehouse_id="wh-456")
        resolved, status = resolve_task_cluster(task, [])
        assert resolved is None
        assert status == "warehouse"

    def test_pipeline_task(self):
        task = TaskConfig(task_key="run_dlt",
                          pipeline_task={"pipeline_id": "${resources.pipelines.bronze_dlt.id}"})
        resolved, status = resolve_task_cluster(task, [])
        assert resolved is None
        assert status == "pipeline_task"

    def test_no_cluster_config(self):
        task = make_task()
        resolved, status = resolve_task_cluster(task, [])
        assert resolved is None
        assert status is None


# ─── Worker Count ─────────────────────────────────────────────────────────────

class TestExtractWorkerCount:
    def test_fixed_workers(self):
        cluster = make_cluster(num_workers=4)
        assert extract_worker_count(cluster) == 4

    def test_autoscale_average(self):
        autoscale = AutoscaleConfig(min_workers=2, max_workers=10)
        cluster = make_cluster(num_workers=0, autoscale=autoscale)
        assert extract_worker_count(cluster) == 6.0

    def test_no_workers(self):
        cluster = make_cluster(num_workers=0)
        assert extract_worker_count(cluster) == 0


# ─── Photon Detection ────────────────────────────────────────────────────────

class TestDetectPhotonJob:
    def test_enable_photon_flag(self):
        cluster = make_cluster(enable_photon=True)
        assert detect_photon_job(cluster) is True

    def test_photon_in_spark_conf(self):
        cluster = make_cluster(spark_conf={"spark.databricks.photon.enabled": "true"})
        assert detect_photon_job(cluster) is True

    def test_no_photon(self):
        cluster = make_cluster()
        assert detect_photon_job(cluster) is False


class TestDetectPhotonPipeline:
    def test_cluster_level_photon(self):
        cluster = make_pipeline_cluster(enable_photon=True)
        pipeline = Pipeline(name="p", clusters=[cluster])
        assert detect_photon_pipeline(pipeline, cluster) is True

    def test_configuration_enable_photon(self):
        cluster = make_pipeline_cluster()
        pipeline = Pipeline(name="p", clusters=[cluster], configuration={"enable_photon": True})
        assert detect_photon_pipeline(pipeline, cluster) is True

    def test_pipeline_level_photon(self):
        cluster = make_pipeline_cluster()
        pipeline = Pipeline(name="p", clusters=[cluster], photon=True)
        assert detect_photon_pipeline(pipeline, cluster) is True

    def test_no_photon(self):
        cluster = make_pipeline_cluster()
        pipeline = Pipeline(name="p", clusters=[cluster])
        assert detect_photon_pipeline(pipeline, cluster) is False


# ─── DLT Edition ──────────────────────────────────────────────────────────────

class TestResolveDLTEdition:
    def test_default_pro(self):
        pipeline = Pipeline(name="p")
        assert resolve_dlt_edition(pipeline) == DLTEdition.PRO

    def test_core(self):
        pipeline = Pipeline(name="p", configuration={"edition": "core"})
        assert resolve_dlt_edition(pipeline) == DLTEdition.CORE

    def test_advanced(self):
        pipeline = Pipeline(name="p", configuration={"edition": "advanced"})
        assert resolve_dlt_edition(pipeline) == DLTEdition.ADVANCED

    def test_case_insensitive(self):
        pipeline = Pipeline(name="p", configuration={"edition": "CORE"})
        assert resolve_dlt_edition(pipeline) == DLTEdition.CORE

    def test_top_level_edition_field(self):
        """pipeline.edition (top-level) is read directly — no configuration block needed."""
        pipeline = Pipeline(name="p", edition="ADVANCED")
        assert resolve_dlt_edition(pipeline) == DLTEdition.ADVANCED

    def test_top_level_edition_takes_precedence(self):
        """pipeline.edition wins over configuration['edition'] when both are set."""
        pipeline = Pipeline(name="p", edition="core", configuration={"edition": "advanced"})
        assert resolve_dlt_edition(pipeline) == DLTEdition.CORE


# ─── Monthly Hours ────────────────────────────────────────────────────────────

class TestCalculateMonthlyHours:
    def test_continuous(self, calc):
        config = {"continuous": True}
        hours = calculate_monthly_hours(config, calc, "job", "test", 30.0, {})
        assert hours == 730

    def test_triggered(self, calc):
        config = {"schedule": {"quartz_cron_expression": "0 0 2 * * ?"}}
        hours = calculate_monthly_hours(config, calc, "job", "test", 30.0, {})
        assert hours is not None
        assert hours > 0

    def test_manual_returns_none(self, calc):
        config = {}
        hours = calculate_monthly_hours(config, calc, "job", "test", 30.0, {})
        assert hours is None

    def test_duration_override(self, calc):
        config = {"schedule": {"quartz_cron_expression": "0 0 2 * * ?"}}
        overrides = {("job", "test", None): 60.0}
        hours_60 = calculate_monthly_hours(config, calc, "job", "test", 30.0, overrides)
        hours_30 = calculate_monthly_hours(config, calc, "job", "test", 30.0, {})
        assert hours_60 > hours_30


# ─── Job Cost Calculation ─────────────────────────────────────────────────────

class TestCalculateJobCosts:
    def test_serverless_job(self, calc, pricing):
        task = make_task()
        job = make_job(
            tasks=[task],
            schedule=ScheduleConfig(quartz_cron_expression="0 0 2 * * ?"),
        )
        results = calculate_job_costs("sj", job, calc, pricing, 30.0, {})
        assert len(results) == 1
        assert results[0].status == "serverless"
        assert results[0].monthly_hours > 0

    def test_manual_job(self, calc, pricing):
        cluster = make_cluster()
        task = make_task(new_cluster=cluster)
        job = make_job(tasks=[task])  # no schedule
        results = calculate_job_costs("mj", job, calc, pricing, 30.0, {})
        assert len(results) == 1
        assert results[0].status == "manual"

    def test_ok_job_single_task(self, calc, pricing):
        cluster = make_cluster()
        task = make_task(new_cluster=cluster)
        job = make_job(
            tasks=[task],
            schedule=ScheduleConfig(quartz_cron_expression="0 0 2 * * ?"),
        )
        results = calculate_job_costs("ok", job, calc, pricing, 30.0, {})
        assert len(results) == 1
        r = results[0]
        assert r.status == "ok"
        assert r.task_key == "task1"
        assert r.total_cost > 0
        assert r.vm_cost > 0
        assert r.dbu_cost > 0
        assert r.instance_name == "Standard_D4s_v3"

    def test_multi_task_different_clusters(self, calc, pricing):
        cluster_a = make_cluster(node_type_id="Standard_D4s_v3", num_workers=2)
        cluster_b = make_cluster(node_type_id="Standard_D8s_v3", num_workers=4)
        task_a = TaskConfig(task_key="ingest", new_cluster=cluster_a)
        task_b = TaskConfig(task_key="transform", new_cluster=cluster_b)
        job = make_job(
            tasks=[task_a, task_b],
            schedule=ScheduleConfig(quartz_cron_expression="0 0 2 * * ?"),
        )
        results = calculate_job_costs("multi", job, calc, pricing, 30.0, {})
        assert len(results) == 2
        assert results[0].task_key == "ingest"
        assert results[1].task_key == "transform"
        assert results[0].instance_name == "Standard_D4s_v3"
        assert results[1].instance_name == "Standard_D8s_v3"

    def test_multi_task_per_task_duration(self, calc, pricing):
        cluster = make_cluster()
        task_a = TaskConfig(task_key="fast", new_cluster=cluster)
        task_b = TaskConfig(task_key="slow", new_cluster=cluster)
        job = make_job(
            tasks=[task_a, task_b],
            schedule=ScheduleConfig(quartz_cron_expression="0 0 2 * * ?"),
        )
        overrides = {
            ("job", "dur_job", "fast"): 10.0,
            ("job", "dur_job", "slow"): 60.0,
        }
        results = calculate_job_costs("dur_job", job, calc, pricing, 30.0, overrides)
        assert len(results) == 2
        fast = next(r for r in results if r.task_key == "fast")
        slow = next(r for r in results if r.task_key == "slow")
        assert slow.monthly_hours > fast.monthly_hours

    def test_disabled_tasks(self, calc, pricing):
        cluster = make_cluster()
        task = make_task(new_cluster=cluster, disabled=True)
        job = make_job(
            tasks=[task],
            schedule=ScheduleConfig(quartz_cron_expression="0 0 2 * * ?"),
        )
        results = calculate_job_costs("dj", job, calc, pricing, 30.0, {})
        assert len(results) == 1
        assert results[0].status == "disabled"

    def test_existing_cluster(self, calc, pricing):
        task = make_task(existing_cluster_id="abc-123")
        job = make_job(
            tasks=[task],
            schedule=ScheduleConfig(quartz_cron_expression="0 0 2 * * ?"),
        )
        results = calculate_job_costs("ec", job, calc, pricing, 30.0, {})
        assert len(results) == 1
        assert results[0].status == "existing_cluster"

    def test_pipeline_task_emits_pipeline_task_status(self, calc, pricing):
        """A job that triggers a DLT pipeline emits status='pipeline_task', not 'serverless'."""
        task = TaskConfig(task_key="run_bronze_pipeline",
                          pipeline_task={"pipeline_id": "${resources.pipelines.bronze_dlt.id}"})
        job = make_job(
            tasks=[task],
            schedule=ScheduleConfig(quartz_cron_expression="0 0 4 * * ?"),
        )
        results = calculate_job_costs("bronze_dlt_scheduler", job, calc, pricing, 30.0, {})
        assert len(results) == 1
        assert results[0].status == "pipeline_task"
        assert results[0].total_cost == 0.0
        assert results[0].instance_name == "DLT Pipeline"


# ─── Pipeline Cost Calculation ────────────────────────────────────────────────

class TestCalculatePipelineCost:
    def test_serverless_pipeline(self, calc, pricing):
        pipeline = Pipeline(name="sp", serverless=True,
                           trigger={"cron": {"quartz_cron_expression": "0 0 2 * * ?"}})
        result = calculate_pipeline_cost("sp", pipeline, calc, pricing, 30.0, {})
        assert result.status == "serverless"

    def test_manual_pipeline(self, calc, pricing):
        cluster = make_pipeline_cluster()
        pipeline = Pipeline(name="mp", clusters=[cluster])  # no trigger
        result = calculate_pipeline_cost("mp", pipeline, calc, pricing, 30.0, {})
        assert result.status == "manual"

    def test_ok_pipeline(self, calc, pricing):
        cluster = make_pipeline_cluster()
        pipeline = Pipeline(
            name="op", clusters=[cluster],
            trigger={"cron": {"quartz_cron_expression": "0 0 2 * * ?"}},
        )
        result = calculate_pipeline_cost("op", pipeline, calc, pricing, 30.0, {})
        assert result.status == "ok"
        assert result.total_cost > 0
        assert result.vm_cost > 0   # non-serverless DLT includes VM cost
        assert result.dbu_cost > 0
        assert result.edition == "pro"  # default

    def test_continuous_pipeline_uses_730h(self, calc, pricing):
        """A continuous pipeline (no schedule) must use 730h/month, not 0h."""
        cluster = make_pipeline_cluster()
        pipeline = Pipeline(name="cp", continuous=True, clusters=[cluster])
        result = calculate_pipeline_cost("cp", pipeline, calc, pricing, 30.0, {})
        assert result.status == "ok"
        assert result.monthly_hours == 730
        assert result.total_cost > 0

    def test_continuous_pipeline_ignores_cached_duration(self, calc, pricing):
        """Duration cache entries must not affect a continuous pipeline's hours."""
        cluster = make_pipeline_cluster()
        pipeline = Pipeline(name="cp2", continuous=True, clusters=[cluster])
        overrides = {("pipeline", "cp2", None): 45.0}  # stale cache entry
        result = calculate_pipeline_cost("cp2", pipeline, calc, pricing, 30.0, overrides)
        assert result.monthly_hours == 730

    def test_continuous_false_without_schedule_is_manual(self, calc, pricing):
        """continuous=False + no schedule/trigger → manual (not treated as continuous)."""
        cluster = make_pipeline_cluster()
        pipeline = Pipeline(name="tp", continuous=False, clusters=[cluster])
        result = calculate_pipeline_cost("tp", pipeline, calc, pricing, 30.0, {})
        assert result.status == "manual"


# ─── Warehouse Cost Calculation ───────────────────────────────────────────────

class TestCalculateWarehouseCost:
    def test_ok_warehouse(self, pricing):
        wh = Warehouse(name="wh", cluster_size="Medium", enable_serverless_compute=True)
        result = calculate_warehouse_cost("wh", wh, pricing)
        assert result.status == "ok"
        assert result.total_cost > 0
        assert result.monthly_hours == 730.0

    def test_error_warehouse(self, pricing):
        wh = Warehouse(name="wh", cluster_size="Gigantic", enable_serverless_compute=True)
        result = calculate_warehouse_cost("wh", wh, pricing)
        assert result.status == "error"
        assert result.error_message is not None


# ─── Breakdown Result ─────────────────────────────────────────────────────────

class TestBreakdownResult:
    def test_total_cost(self):
        r = BreakdownResult(
            jobs=[ResourceCost(name="j", resource_type="job", total_cost=100)],
            pipelines=[ResourceCost(name="p", resource_type="pipeline", total_cost=200)],
            warehouses=[ResourceCost(name="w", resource_type="warehouse", total_cost=50)],
        )
        assert r.total_cost == 350

    def test_section_totals(self):
        r = BreakdownResult(
            jobs=[ResourceCost(name="j1", resource_type="job", total_cost=100),
                  ResourceCost(name="j2", resource_type="job", total_cost=50)],
            pipelines=[],
            warehouses=[],
        )
        assert r.jobs_total == 150
        assert r.pipelines_total == 0
        assert r.warehouses_total == 0

    def test_empty_result(self):
        r = BreakdownResult()
        assert r.total_cost == 0


# ─── Full Breakdown Integration ───────────────────────────────────────────────

class TestCalculateBreakdown:
    def test_full_breakdown(self, calc, pricing):
        cluster = make_cluster()
        task = make_task(new_cluster=cluster)
        job = make_job(
            tasks=[task],
            schedule=ScheduleConfig(quartz_cron_expression="0 0 2 * * ?"),
        )
        wh = Warehouse(name="wh", cluster_size="Medium", enable_serverless_compute=True)

        resources = BundleResources(
            jobs={"test_job": job},
            pipelines={},
            warehouses={"test_wh": wh},
        )
        result = calculate_breakdown(resources, calc, pricing, 30.0, {})

        assert len(result.jobs) == 1
        assert len(result.warehouses) == 0  # warehouses are now costed inline via job tasks
        assert result.total_cost > 0


# ─── Warehouse Reference Resolution ──────────────────────────────────────────

class TestResolveWarehouseFromRef:
    def test_valid_bundle_ref(self):
        wh = Warehouse(name="wh", cluster_size="X-Small", enable_serverless_compute=True)
        result = resolve_warehouse_from_ref(
            "${resources.sql_warehouses.my_wh.id}", {"my_wh": wh}
        )
        assert result is wh

    def test_ref_not_in_dict(self):
        result = resolve_warehouse_from_ref(
            "${resources.sql_warehouses.missing.id}", {}
        )
        assert result is None

    def test_non_ref_string(self):
        wh = Warehouse(name="wh", cluster_size="Medium", enable_serverless_compute=False)
        result = resolve_warehouse_from_ref("actual-warehouse-id-123", {"wh": wh})
        assert result is None


# ─── Warehouse Task in Jobs Table ─────────────────────────────────────────────

class TestWarehouseTaskInJobCosts:
    def test_warehouse_task_emits_row(self, calc, pricing):
        """A sql_task with warehouse_id must produce a ResourceCost(status='warehouse')."""
        task = make_task(warehouse_id="${resources.sql_warehouses.my_wh.id}")
        job = make_job(
            tasks=[task],
            schedule=ScheduleConfig(quartz_cron_expression="0 0 6 * * ?"),
        )
        wh = Warehouse(name="wh", cluster_size="X-Small", enable_serverless_compute=True)
        costs = calculate_job_costs(
            "sql_job", job, calc, pricing, 30.0, {},
            warehouses={"my_wh": wh},
        )
        assert len(costs) == 1
        assert costs[0].status == "warehouse"
        assert costs[0].task_key == "task1"
        assert costs[0].instance_name == "X-Small SQL Serverless"
        assert costs[0].monthly_hours > 0

    def test_warehouse_task_without_warehouses_dict(self, calc, pricing):
        """Warehouse task without a warehouses dict falls back to 'SQL Warehouse' label."""
        task = make_task(warehouse_id="${resources.sql_warehouses.my_wh.id}")
        job = make_job(
            tasks=[task],
            schedule=ScheduleConfig(quartz_cron_expression="0 0 6 * * ?"),
        )
        costs = calculate_job_costs("sql_job", job, calc, pricing, 30.0, {})
        assert len(costs) == 1
        assert costs[0].status == "warehouse"
        assert costs[0].instance_name == "SQL Warehouse"

    def test_warehouse_task_not_serverless(self, calc, pricing):
        """Classic (non-serverless) warehouse shows 'X-Small SQL Classic'."""
        task = make_task(warehouse_id="${resources.sql_warehouses.classic_wh.id}")
        job = make_job(
            tasks=[task],
            schedule=ScheduleConfig(quartz_cron_expression="0 0 6 * * ?"),
        )
        wh = Warehouse(name="wh", cluster_size="X-Small", enable_serverless_compute=False)
        costs = calculate_job_costs(
            "sql_job", job, calc, pricing, 30.0, {},
            warehouses={"classic_wh": wh},
        )
        assert costs[0].instance_name == "X-Small SQL Classic"

    def test_warehouse_cost_instance_name(self, pricing):
        """calculate_warehouse_cost must store cluster_size in instance_name."""
        wh = Warehouse(name="wh", cluster_size="X-Small", enable_serverless_compute=True)
        result = calculate_warehouse_cost("my_wh", wh, pricing)
        assert result.instance_name == "X-Small"


# ─── _compute_pipeline_vm_hourly ──────────────────────────────────────────────

class TestComputePipelineVmHourly:
    def test_no_first_on_demand_all_workers_use_pricing_model(self):
        from dbcost.services.cost_engine import _compute_pipeline_vm_hourly
        from unittest.mock import MagicMock

        pricing = MagicMock()
        pricing.get_vm_price.side_effect = lambda inst, model: {
            ("Standard_D4s_v3", "pay_as_you_go"): 0.20,
            ("Standard_D4s_v3", "spot"): 0.05,
        }[(inst, model)]

        driver_h, worker_h = _compute_pipeline_vm_hourly(
            pricing_service=pricing,
            instance_name="Standard_D4s_v3",
            driver_instance_name="Standard_D4s_v3",
            num_workers=2.0,
            pricing_model="pay_as_you_go",
            first_on_demand=None,
        )
        assert driver_h == 0.20
        assert worker_h == 0.40  # 2 × 0.20

    def test_first_on_demand_forces_driver_to_pay_as_you_go(self):
        from dbcost.services.cost_engine import _compute_pipeline_vm_hourly
        from unittest.mock import MagicMock

        pricing = MagicMock()
        pricing.get_vm_price.side_effect = lambda inst, model: {
            ("Standard_D4s_v3", "pay_as_you_go"): 0.20,
            ("Standard_D4s_v3", "spot"): 0.05,
        }[(inst, model)]

        driver_h, worker_h = _compute_pipeline_vm_hourly(
            pricing_service=pricing,
            instance_name="Standard_D4s_v3",
            driver_instance_name="Standard_D4s_v3",
            num_workers=2.0,
            pricing_model="spot",
            first_on_demand=1,
        )
        # first_on_demand=1: driver is on-demand; workers: 0 on-demand + 2 spot
        assert driver_h == 0.20
        assert worker_h == 0.10  # 2 × 0.05 (spot)

    def test_zero_workers_returns_zero_worker_cost(self):
        from dbcost.services.cost_engine import _compute_pipeline_vm_hourly
        from unittest.mock import MagicMock

        pricing = MagicMock()
        pricing.get_vm_price.return_value = 0.20

        driver_h, worker_h = _compute_pipeline_vm_hourly(
            pricing_service=pricing,
            instance_name="Standard_D4s_v3",
            driver_instance_name="Standard_D4s_v3",
            num_workers=0.0,
            pricing_model="pay_as_you_go",
            first_on_demand=None,
        )
        assert worker_h == 0.0
