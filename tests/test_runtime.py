"""Tests for runtime duration estimation."""

import pytest
from dbcost.runtime import (
    RuntimeCalculator,
    SchedulingMode,
    RuntimeEstimation,
    DurationEstimate,
    DurationEstimateStore
)


class TestRuntimeCalculator:
    """Test runtime calculation for continuous and triggered modes."""

    def test_continuous_mode_fixed_730_hours(self):
        """Test continuous mode always returns 730 hours."""
        calc = RuntimeCalculator()
        result = calc.calculate_continuous()

        assert result.mode == SchedulingMode.CONTINUOUS
        assert result.monthly_hours == 730
        assert result.runs_per_month is None
        assert result.safety_factor == 1.0

    def test_triggered_daily_job(self):
        """Test daily job at 2pm, 30 min runtime."""
        calc = RuntimeCalculator(safety_factor=1.0)  # No buffer for testing

        # Daily at 14:00, 30 minutes per run
        result = calc.calculate_triggered(
            cron_expression="0 14 * * ?",
            duration_per_run_minutes=30
        )

        assert result.mode == SchedulingMode.TRIGGERED
        # ~30 runs/month × 30 min = 15 hours
        assert 14 <= result.monthly_hours <= 16
        assert 29 <= result.runs_per_month <= 31
        assert result.duration_per_run_minutes == 30

    def test_triggered_with_safety_factor(self):
        """Test safety factor applied to triggered jobs."""
        calc = RuntimeCalculator(safety_factor=1.2)

        result = calc.calculate_triggered(
            cron_expression="0 14 * * ?",
            duration_per_run_minutes=30
        )

        # 30 runs × 30 min × 1.2 safety = 18 hours
        assert 17 <= result.monthly_hours <= 19
        assert result.safety_factor == 1.2

    def test_triggered_custom_safety_factor(self):
        """Test custom safety factor overrides default."""
        calc = RuntimeCalculator(safety_factor=1.2)

        result = calc.calculate_triggered(
            cron_expression="0 14 * * ?",
            duration_per_run_minutes=30,
            custom_safety_factor=1.5
        )

        assert result.safety_factor == 1.5
        # 30 runs × 30 min × 1.5 = 22.5 hours
        assert 21 <= result.monthly_hours <= 24

    def test_triggered_hourly_job(self):
        """Test hourly job, 10 min runtime."""
        calc = RuntimeCalculator(safety_factor=1.0)

        result = calc.calculate_triggered(
            cron_expression="0 * * * ?",
            duration_per_run_minutes=10
        )

        # ~730 runs/month × 10 min = 121.7 hours
        assert 120 <= result.monthly_hours <= 125
        assert 720 <= result.runs_per_month <= 750

    def test_triggered_weekly_job(self):
        """Test weekly job, 2 hour runtime."""
        calc = RuntimeCalculator(safety_factor=1.0)

        result = calc.calculate_triggered(
            cron_expression="0 9 * * 1",  # Monday 9am
            duration_per_run_minutes=120
        )

        # ~4 runs/month × 120 min = 8 hours
        assert 7 <= result.monthly_hours <= 11
        assert 4 <= result.runs_per_month <= 5


class TestRuntimeCalculatorFromConfig:
    """Test runtime calculation from configuration dicts."""

    def test_continuous_pipeline(self):
        """Test continuous DLT pipeline config."""
        calc = RuntimeCalculator()
        config = {"continuous": True, "name": "streaming_pipeline"}

        result = calc.calculate_from_config(config)

        assert result.mode == SchedulingMode.CONTINUOUS
        assert result.monthly_hours == 730

    def test_continuous_job(self):
        """Test continuous job config."""
        calc = RuntimeCalculator()
        config = {"continuous": {"pause_status": "UNPAUSED"}}

        result = calc.calculate_from_config(config)

        assert result.mode == SchedulingMode.CONTINUOUS

    def test_triggered_job_with_schedule(self):
        """Test triggered job with cron schedule."""
        calc = RuntimeCalculator(safety_factor=1.0)
        config = {
            "schedule": {
                "quartz_cron_expression": "0 14 * * ?",
                "timezone_id": "UTC"
            }
        }

        result = calc.calculate_from_config(config, duration_per_run_minutes=45)

        assert result.mode == SchedulingMode.TRIGGERED
        # ~30 runs × 45 min = 22.5 hours
        assert 20 <= result.monthly_hours <= 25

    def test_triggered_pipeline_with_cron(self):
        """Test triggered pipeline with cron in trigger field."""
        calc = RuntimeCalculator(safety_factor=1.0)
        config = {
            "continuous": False,
            "trigger": {
                "cron": {
                    "quartz_cron_expression": "0 0 * * ?",  # Daily midnight
                    "timezone_id": "UTC"
                }
            }
        }

        result = calc.calculate_from_config(config, duration_per_run_minutes=60)

        assert result.mode == SchedulingMode.TRIGGERED
        # ~30 runs × 60 min = 30 hours
        assert 29 <= result.monthly_hours <= 31

    def test_triggered_without_duration_raises_error(self):
        """Test triggered mode without duration raises ValueError."""
        calc = RuntimeCalculator()
        config = {
            "schedule": {"quartz_cron_expression": "0 14 * * ?"}
        }

        with pytest.raises(ValueError, match="duration_per_run_minutes required"):
            calc.calculate_from_config(config)

    def test_no_schedule_raises_error(self):
        """Test config without schedule raises ValueError."""
        calc = RuntimeCalculator()
        config = {"name": "some_job"}

        with pytest.raises(ValueError, match="No schedule found"):
            calc.calculate_from_config(config, duration_per_run_minutes=30)


class TestRuntimeEstimation:
    """Test RuntimeEstimation model."""

    def test_str_continuous(self):
        """Test string representation for continuous mode."""
        est = RuntimeEstimation(
            mode=SchedulingMode.CONTINUOUS,
            monthly_hours=730
        )

        assert str(est) == "730.0h/month (continuous)"

    def test_str_triggered(self):
        """Test string representation for triggered mode."""
        est = RuntimeEstimation(
            mode=SchedulingMode.TRIGGERED,
            monthly_hours=15.0,
            runs_per_month=30,
            duration_per_run_minutes=30
        )

        assert "15.0h/month" in str(est)
        assert "30 runs" in str(est)
        assert "30.0min" in str(est)


class TestDurationEstimate:
    """Test DurationEstimate model."""

    def test_valid_estimate(self):
        """Test creating valid duration estimate."""
        est = DurationEstimate(
            resource_name="daily_etl",
            resource_type="job",
            duration_minutes=45.5,
            confidence="high",
            based_on="staging runs average"
        )

        assert est.resource_name == "daily_etl"
        assert est.resource_type == "job"
        assert est.duration_minutes == 45.5

    def test_invalid_resource_type(self):
        """Test invalid resource type raises error."""
        with pytest.raises(ValueError, match="resource_type must be one of"):
            DurationEstimate(
                resource_name="test",
                resource_type="invalid",
                duration_minutes=30
            )

    def test_negative_duration(self):
        """Test negative duration raises error."""
        with pytest.raises(ValueError):
            DurationEstimate(
                resource_name="test",
                resource_type="job",
                duration_minutes=-10
            )

    def test_zero_duration(self):
        """Test zero duration raises error."""
        with pytest.raises(ValueError):
            DurationEstimate(
                resource_name="test",
                resource_type="job",
                duration_minutes=0
            )

    def test_resource_type_normalized(self):
        """Test resource type is normalized to lowercase."""
        est = DurationEstimate(
            resource_name="test",
            resource_type="JOB",
            duration_minutes=30
        )

        assert est.resource_type == "job"


class TestDurationEstimateStore:
    """Test DurationEstimateStore for managing estimates."""

    def test_add_and_get(self):
        """Test adding and retrieving estimates."""
        store = DurationEstimateStore()
        est = DurationEstimate(
            resource_name="daily_etl",
            resource_type="job",
            duration_minutes=45
        )

        store.add(est)
        retrieved = store.get("daily_etl", "job")

        assert retrieved is not None
        assert retrieved.duration_minutes == 45

    def test_get_nonexistent(self):
        """Test getting nonexistent estimate returns None."""
        store = DurationEstimateStore()
        result = store.get("nonexistent", "job")

        assert result is None

    def test_update_existing(self):
        """Test updating existing estimate."""
        store = DurationEstimateStore()

        # Add initial
        est1 = DurationEstimate(
            resource_name="etl",
            resource_type="job",
            duration_minutes=30
        )
        store.add(est1)

        # Update
        est2 = DurationEstimate(
            resource_name="etl",
            resource_type="job",
            duration_minutes=45
        )
        store.add(est2)

        retrieved = store.get("etl", "job")
        assert retrieved.duration_minutes == 45

    def test_load_from_dict(self):
        """Test loading estimates from dictionary."""
        store = DurationEstimateStore()
        data = {
            "jobs": {
                "daily_etl": {
                    "duration_minutes": 45,
                    "confidence": "high",
                    "based_on": "staging runs"
                },
                "weekly_report": {
                    "duration_minutes": 120
                }
            },
            "pipelines": {
                "data_pipeline": {
                    "duration_minutes": 60,
                    "confidence": "medium"
                }
            }
        }

        store.load_from_dict(data)

        # Check job estimates loaded
        job1 = store.get("daily_etl", "job")
        assert job1 is not None
        assert job1.duration_minutes == 45
        assert job1.confidence == "high"

        job2 = store.get("weekly_report", "job")
        assert job2 is not None
        assert job2.duration_minutes == 120

        # Check pipeline estimate loaded
        pipeline = store.get("data_pipeline", "pipeline")
        assert pipeline is not None
        assert pipeline.duration_minutes == 60

    def test_to_dict(self):
        """Test exporting estimates to dictionary."""
        store = DurationEstimateStore()

        store.add(DurationEstimate(
            resource_name="etl",
            resource_type="job",
            duration_minutes=45,
            confidence="high"
        ))
        store.add(DurationEstimate(
            resource_name="pipeline",
            resource_type="pipeline",
            duration_minutes=60
        ))

        result = store.to_dict()

        assert "jobs" in result
        assert "etl" in result["jobs"]
        assert result["jobs"]["etl"]["duration_minutes"] == 45
        assert result["jobs"]["etl"]["confidence"] == "high"

        assert "pipelines" in result
        assert "pipeline" in result["pipelines"]
        assert result["pipelines"]["pipeline"]["duration_minutes"] == 60

    def test_multiple_resource_types(self):
        """Test storing different resource types separately."""
        store = DurationEstimateStore()

        # Same name, different types
        store.add(DurationEstimate(
            resource_name="daily_process",
            resource_type="job",
            duration_minutes=30
        ))
        store.add(DurationEstimate(
            resource_name="daily_process",
            resource_type="pipeline",
            duration_minutes=60
        ))

        job_est = store.get("daily_process", "job")
        pipeline_est = store.get("daily_process", "pipeline")

        assert job_est.duration_minutes == 30
        assert pipeline_est.duration_minutes == 60


class TestRuntimeCalculatorIntegration:
    """Integration tests combining calculator with estimate store."""

    def test_full_workflow_triggered_job(self):
        """Test complete workflow: config + estimate -> runtime."""
        # Setup
        store = DurationEstimateStore()
        store.load_from_dict({
            "jobs": {
                "daily_etl": {"duration_minutes": 45}
            }
        })

        calc = RuntimeCalculator(safety_factor=1.2)
        config = {
            "schedule": {"quartz_cron_expression": "0 14 * * ?"}
        }

        # Get estimate from store
        estimate = store.get("daily_etl", "job")
        assert estimate is not None

        # Calculate runtime
        result = calc.calculate_from_config(
            config,
            duration_per_run_minutes=estimate.duration_minutes
        )

        assert result.mode == SchedulingMode.TRIGGERED
        # ~30 runs × 45 min × 1.2 safety = 27 hours
        assert 25 <= result.monthly_hours <= 29

    def test_full_workflow_continuous_pipeline(self):
        """Test continuous pipeline (no estimate needed)."""
        calc = RuntimeCalculator()
        config = {"continuous": True}

        result = calc.calculate_from_config(config)

        assert result.mode == SchedulingMode.CONTINUOUS
        assert result.monthly_hours == 730
