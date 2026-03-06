"""Tests for runtime duration estimation."""

import pytest
from dbcost.services.runtime import RuntimeCalculator, RuntimeEstimation
from dbcost.domain.enums import SchedulingMode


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

