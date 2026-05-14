"""Tests for cron expression parser."""

import pytest
from finowl.ingestion.schedule_parser import CronParser, estimate_monthly_runs_cron


class TestCronParser:
    """Test cron expression parsing."""

    def test_parse_quartz_7_field(self):
        """Test parsing Quartz cron with 7 fields (with seconds and year)."""
        parser = CronParser("0 30 14 * * ? 2024")
        assert parser.minutes == "30"
        assert parser.hours == "14"
        assert parser.day_of_month == "*"
        assert parser.month == "*"
        assert parser.day_of_week == "?"

    def test_parse_quartz_6_field(self):
        """Test parsing Quartz cron with 6 fields (with seconds, no year)."""
        parser = CronParser("0 30 14 * * ?")
        assert parser.minutes == "30"
        assert parser.hours == "14"

    def test_parse_standard_5_field(self):
        """Test parsing standard cron with 5 fields."""
        parser = CronParser("30 14 * * 1")
        assert parser.minutes == "30"
        assert parser.hours == "14"
        assert parser.day_of_month == "*"
        assert parser.month == "*"
        assert parser.day_of_week == "1"

    def test_invalid_expression(self):
        """Test invalid cron expression raises error."""
        with pytest.raises(ValueError, match="Invalid cron expression"):
            CronParser("invalid")

    def test_daily_at_2pm(self):
        """Test daily job at 14:00 = 30 runs/month."""
        parser = CronParser("0 14 * * ?")
        # Average days in month ~30
        runs = parser.calculate_monthly_executions(2024, 1)  # January has 31 days
        assert runs == 31

    def test_hourly(self):
        """Test hourly job = 24 × ~30 = ~720 runs/month."""
        parser = CronParser("0 * * * ?")
        runs = parser.calculate_monthly_executions(2024, 1)
        assert runs == 24 * 31  # 744 for January

    def test_every_15_minutes(self):
        """Test every 15 minutes = 96 runs/day."""
        parser = CronParser("*/15 * * * ?")
        runs = parser.calculate_monthly_executions(2024, 1)
        # 4 runs/hour × 24 hours × 31 days
        assert runs == 4 * 24 * 31

    def test_weekdays_only(self):
        """Test Monday-Friday at 9am."""
        # 0 9 * * 1-5 (Monday=1 to Friday=5 in Quartz)
        parser = CronParser("0 9 * * 1-5")
        runs = parser.calculate_monthly_executions(2024, 1)  # January 2024
        # Count weekdays in January 2024: 23 weekdays
        assert runs == 23

    def test_specific_days(self):
        """Test runs on 1st and 15th of month."""
        parser = CronParser("0 12 1,15 * ?")
        runs = parser.calculate_monthly_executions(2024, 1)
        assert runs == 2

    def test_multiple_times_per_day(self):
        """Test twice daily (8am and 6pm)."""
        parser = CronParser("0 8,18 * * ?")
        runs = parser.calculate_monthly_executions(2024, 1)
        assert runs == 2 * 31

    def test_weekly(self):
        """Test weekly on Monday at 9am."""
        parser = CronParser("0 9 * * 1")
        runs = parser.calculate_monthly_executions(2024, 1)
        # Mondays in January 2024: 1, 8, 15, 22, 29
        assert runs == 5

    def test_first_of_month(self):
        """Test first day of month."""
        parser = CronParser("0 0 1 * ?")
        runs = parser.calculate_monthly_executions(2024, 1)
        assert runs == 1

    def test_range_hours(self):
        """Test range of hours (9am-5pm = 9 hours)."""
        parser = CronParser("0 9-17 * * ?")
        runs = parser.calculate_monthly_executions(2024, 1)
        assert runs == 9 * 31

    def test_step_values(self):
        """Test step values (every 6 hours)."""
        parser = CronParser("0 0/6 * * ?")
        runs = parser.calculate_monthly_executions(2024, 1)
        # 0, 6, 12, 18 = 4 times/day
        assert runs == 4 * 31

    def test_february_leap_year(self):
        """Test February in leap year."""
        parser = CronParser("0 12 * * ?")
        runs = parser.calculate_monthly_executions(2024, 2)  # 2024 is leap year
        assert runs == 29

    def test_february_non_leap_year(self):
        """Test February in non-leap year."""
        parser = CronParser("0 12 * * ?")
        runs = parser.calculate_monthly_executions(2023, 2)
        assert runs == 28


class TestEstimateMonthlyRuns:
    """Test convenience function for monthly run estimation."""

    def test_daily_average(self):
        """Test daily job averages to ~30 runs/month."""
        runs = estimate_monthly_runs_cron("0 14 * * ?")
        # Average across year should be ~30
        assert 29 <= runs <= 31

    def test_hourly_average(self):
        """Test hourly job averages to ~720 runs/month."""
        runs = estimate_monthly_runs_cron("0 * * * ?")
        # Average: 24 hours × 30.4 days ≈ 730
        assert 725 <= runs <= 735

    def test_weekly_average(self):
        """Test weekly job averages to ~4 runs/month."""
        runs = estimate_monthly_runs_cron("0 9 * * 1")
        # Most months have 4-5 Mondays
        assert 4 <= runs <= 5

    def test_business_hours_weekdays(self):
        """Test business hours on weekdays."""
        # Every hour 9am-5pm, Monday-Friday
        runs = estimate_monthly_runs_cron("0 9-17 * * 1-5")
        # 9 hours × ~22 weekdays = ~198
        assert 190 <= runs <= 210


class TestCronParserEdgeCases:
    """Test edge cases and special scenarios."""

    def test_every_minute(self):
        """Test every minute of every day."""
        parser = CronParser("* * * * ?")
        runs = parser.calculate_monthly_executions(2024, 1)
        # 60 min × 24 hours × 31 days
        assert runs == 60 * 24 * 31

    def test_last_day_of_month(self):
        """Test last day of month (31 only exists in some months)."""
        parser = CronParser("0 12 31 * ?")
        # January has 31 days
        assert parser.calculate_monthly_executions(2024, 1) == 1
        # February doesn't have 31st
        assert parser.calculate_monthly_executions(2024, 2) == 0
        # April doesn't have 31st (30 days)
        assert parser.calculate_monthly_executions(2024, 4) == 0

    def test_weekend_only(self):
        """Test Saturday and Sunday only."""
        # 0=Sunday, 6=Saturday in Quartz
        parser = CronParser("0 10 * * 0,6")
        runs = parser.calculate_monthly_executions(2024, 1)
        # January 2024: 4 Saturdays + 4 Sundays = 8
        assert runs == 8

    def test_question_mark_day_field(self):
        """Test ? in day field (no specific day)."""
        parser = CronParser("0 12 ? * 1")
        # Should run every Monday
        runs = parser.calculate_monthly_executions(2024, 1)
        assert runs == 5  # 5 Mondays in January 2024

    def test_both_day_fields_specified(self):
        """Test when both day-of-month and day-of-week are specified (OR logic)."""
        # Run on 1st of month OR Mondays
        parser = CronParser("0 12 1 * 1")
        runs = parser.calculate_monthly_executions(2024, 1)
        # January 2024: 1st is a Monday, so 1 + 4 more Mondays = 5
        # But 1st counts only once (union, not sum)
        assert runs == 5

    def test_specific_month(self):
        """Test specific month only."""
        # Only run in January (month=1)
        parser = CronParser("0 12 1 1 ?")
        # Should run in January
        assert parser.calculate_monthly_executions(2024, 1) == 1
        # Should not run in February
        assert parser.calculate_monthly_executions(2024, 2) == 0
