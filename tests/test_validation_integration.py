"""Integration tests for validation with real files."""

import pytest
from pathlib import Path

from dbcost.validation import validate_inputs
from dbcost.exceptions import FileNotFoundError


class TestValidationIntegration:
    """Integration tests using real databricks.yml and estimation.yml files."""

    def test_validate_real_bundle_files(self):
        """Test validation with actual project files."""
        tests_dir = Path(__file__).parent

        bundle_config, estimation_config = validate_inputs(tests_dir)

        # Validate bundle structure
        assert bundle_config is not None
        assert "bundle" in bundle_config
        assert bundle_config["bundle"]["name"] == "production-data-platform"

        # Validate resources exist
        assert "resources" in bundle_config
        resources = bundle_config["resources"]

        # Check jobs
        assert "jobs" in resources
        assert len(resources["jobs"]) == 2
        assert "daily_etl_job" in resources["jobs"]
        assert "weekly_report_job" in resources["jobs"]

        # Check warehouses
        assert "warehouses" in resources
        assert len(resources["warehouses"]) == 2
        assert "analytics_warehouse" in resources["warehouses"]
        assert "bi_warehouse" in resources["warehouses"]

        # Check pipelines
        assert "pipelines" in resources
        assert len(resources["pipelines"]) == 2
        assert "customer_data_pipeline" in resources["pipelines"]
        assert "events_pipeline" in resources["pipelines"]

        # Validate estimation config
        assert estimation_config is not None
        assert "assumptions" in estimation_config
        assert estimation_config["assumptions"]["autoscaling_avg_workers"] == 0.6
        assert estimation_config["assumptions"]["spot_discount"] == 0.60

        assert "pricing" in estimation_config
        assert "dbu_rates" in estimation_config["pricing"]

        assert "baseline" in estimation_config
        assert estimation_config["baseline"]["unity_catalog"] == 90.00

    def test_validate_bundle_only(self, tmp_path):
        """Test validation when only databricks.yml exists."""
        # Copy real databricks.yml to temp directory
        tests_dir = Path(__file__).parent
        source_bundle = tests_dir / "databricks.yml"
        dest_bundle = tmp_path / "databricks.yml"
        dest_bundle.write_text(source_bundle.read_text())

        bundle_config, estimation_config = validate_inputs(tmp_path)

        assert bundle_config is not None
        assert bundle_config["bundle"]["name"] == "production-data-platform"
        assert estimation_config is None

    def test_missing_bundle_in_empty_dir(self, tmp_path):
        """Test error when databricks.yml is missing."""
        with pytest.raises(FileNotFoundError) as exc_info:
            validate_inputs(tmp_path)

        assert "databricks.yml not found" in str(exc_info.value)