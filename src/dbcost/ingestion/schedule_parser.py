"""Scheduling parser: Quartz cron and Databricks periodic triggers."""

from typing import Set
from datetime import datetime
import calendar


# --- Periodic trigger constants ---

PERIODIC_UNIT_HOURS = {
    "HOURS": 1,
    "DAYS": 24,
    "WEEKS": 168,  # 24 * 7
}

PERIODIC_UNIT_RANGES = {
    "HOURS": (1, 72),
    "DAYS": (1, 31),
    "WEEKS": (1, 8),
}

HOURS_PER_MONTH = 730.0


DAY_NAMES = {
    'SUN': 0, 'MON': 1, 'TUE': 2, 'WED': 3, 'THU': 4, 'FRI': 5, 'SAT': 6,
}

MONTH_NAMES = {
    'JAN': 1, 'FEB': 2, 'MAR': 3, 'APR': 4, 'MAY': 5, 'JUN': 6,
    'JUL': 7, 'AUG': 8, 'SEP': 9, 'OCT': 10, 'NOV': 11, 'DEC': 12,
}


class CronParser:
    """Parse Quartz cron expressions and calculate monthly executions."""

    def __init__(self, cron_expression: str):
        """Initialize parser with cron expression.

        Args:
            cron_expression: Quartz cron format: "seconds minutes hours day month weekday year"
                            Standard cron format also supported: "minutes hours day month weekday"
        """
        self.expression = cron_expression.strip()
        self.parts = self.expression.split()

        # Normalize to standard cron (5 fields) if Quartz format (6-7 fields)
        if len(self.parts) == 7:
            # Quartz: sec min hour day month weekday year -> min hour day month weekday
            self.parts = self.parts[1:6]
        elif len(self.parts) == 6:
            # Quartz without year: sec min hour day month weekday -> min hour day month weekday
            self.parts = self.parts[1:6]
        elif len(self.parts) != 5:
            raise ValueError(f"Invalid cron expression: {cron_expression}")

        self.minutes, self.hours, self.day_of_month, self.month, self.day_of_week = self.parts

    def calculate_monthly_executions(self, year: int = None, month: int = None) -> int:
        """Calculate number of executions in a month."""
        if year is None:
            year = datetime.now().year
        if month is None:
            month = datetime.now().month

        valid_months = self._parse_field(self.month, 1, 12)
        if month not in valid_months:
            return 0

        days_in_month = calendar.monthrange(year, month)[1]

        valid_minutes = self._parse_field(self.minutes, 0, 59)
        valid_hours = self._parse_field(self.hours, 0, 23)
        valid_days = self._parse_day_field(year, month, days_in_month)

        executions_per_day = len(valid_minutes) * len(valid_hours)
        total_executions = executions_per_day * len(valid_days)

        return total_executions

    def _parse_day_field(self, year: int, month: int, days_in_month: int) -> Set[int]:
        """Parse day-of-month and day-of-week fields to get valid days."""
        if self.day_of_month == '?' or self.day_of_month == '*':
            days_from_dom = set(range(1, days_in_month + 1))
        else:
            days_from_dom = self._parse_field(self.day_of_month, 1, days_in_month)

        if self.day_of_week == '?' or self.day_of_week == '*':
            days_from_dow = set(range(1, days_in_month + 1))
        else:
            days_from_dow = self._get_days_from_weekday(year, month, days_in_month)

        if self.day_of_month not in ('*', '?') and self.day_of_week not in ('*', '?'):
            return days_from_dom | days_from_dow
        elif self.day_of_month not in ('*', '?'):
            return days_from_dom
        else:
            return days_from_dow

    def _get_days_from_weekday(self, year: int, month: int, days_in_month: int) -> Set[int]:
        """Get day numbers that match the weekday specification."""
        valid_weekdays = self._parse_field(self.day_of_week, 0, 6)

        matching_days = set()
        for day in range(1, days_in_month + 1):
            weekday = datetime(year, month, day).weekday()
            quartz_weekday = (weekday + 1) % 7
            if quartz_weekday in valid_weekdays:
                matching_days.add(day)

        return matching_days

    def _parse_field(self, field: str, min_val: int, max_val: int) -> Set[int]:
        """Parse a single cron field."""
        if field == '*' or field == '?':
            return set(range(min_val, max_val + 1))

        values = set()
        for part in field.split(','):
            values.update(self._parse_field_part(part, min_val, max_val))

        return values

    @staticmethod
    def _normalize_names(part: str) -> str:
        """Replace named days/months (MON, JAN, etc.) with numeric equivalents."""
        upper = part.upper()
        for name, num in DAY_NAMES.items():
            upper = upper.replace(name, str(num))
        for name, num in MONTH_NAMES.items():
            upper = upper.replace(name, str(num))
        return upper

    def _parse_field_part(self, part: str, min_val: int, max_val: int) -> Set[int]:
        """Parse a single part of a cron field (no commas)."""
        part = self._normalize_names(part)
        values = set()

        if '/' in part:
            range_part, step = part.split('/')
            step = int(step)
            if range_part == '*':
                start, end = min_val, max_val
            elif '-' in range_part:
                start, end = map(int, range_part.split('-'))
            else:
                start = int(range_part)
                end = max_val
            values.update(range(start, end + 1, step))
        elif '-' in part:
            start, end = map(int, part.split('-'))
            values.update(range(start, end + 1))
        else:
            values.add(int(part))

        return {v for v in values if min_val <= v <= max_val}


class PeriodicParser:
    """Parse Databricks periodic triggers and calculate monthly executions."""

    def __init__(self, interval: int, unit: str):
        unit = unit.upper()
        if unit not in PERIODIC_UNIT_RANGES:
            raise ValueError(f"Unknown periodic unit '{unit}'. Valid: {list(PERIODIC_UNIT_RANGES)}")
        min_val, max_val = PERIODIC_UNIT_RANGES[unit]
        if not (min_val <= interval <= max_val):
            raise ValueError(
                f"interval {interval} out of range for unit '{unit}': must be between {min_val} and {max_val}"
            )
        self.interval = interval
        self.unit = unit

    def calculate_monthly_executions(self) -> int:
        hours_per_run = PERIODIC_UNIT_HOURS[self.unit] * self.interval
        return round(HOURS_PER_MONTH / hours_per_run)


def estimate_monthly_runs_cron(cron_expression: str) -> int:
    """Estimate monthly runs from a Quartz or standard cron expression.

    Returns the average across all 12 months of the current year.
    """
    parser = CronParser(cron_expression)
    year = datetime.now().year
    total = sum(parser.calculate_monthly_executions(year, month) for month in range(1, 13))
    return total // 12


def estimate_monthly_runs_from_trigger_type(trigger: dict) -> int:
    """Unified entry point for both cron and periodic triggers.

    Args:
        trigger: Trigger dict with either a 'cron' or 'periodic' key, matching
                 the Databricks bundle YAML structure.
    """
    if trigger.get("cron"):
        cron_expr = trigger["cron"].get("quartz_cron_expression")
        if not cron_expr:
            raise ValueError("cron trigger missing 'quartz_cron_expression'")
        return estimate_monthly_runs_cron(cron_expr)
    elif trigger.get("periodic"):
        p = trigger["periodic"]
        return PeriodicParser(p["interval"], p["unit"]).calculate_monthly_executions()
    else:
        raise ValueError(
            f"Unsupported trigger type. Expected 'cron' or 'periodic', got: {list(trigger.keys())}"
        )
