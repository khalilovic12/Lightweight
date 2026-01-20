"""Tests for input validation."""

import pytest
from pathlib import Path
from tempfile import TemporaryDirectory

from dbcost.validation import validate_databricks_bundle, validate_estimation_config, validate_inputs
from dbcost.exceptions import FileNotFoundError, InvalidYAMLError, ValidationError


class TestValidateDatabricksBundle:
    """Tests for validate_databricks_bundle function."""

    def test_valid_bundle(self, tmp_path):
        """Test validation of a valid databricks.yml file."""
        bundle_path = tmp_path / "databricks.yml"
        bundle_path.write_text("""
bundle:
  name: test-bundle
resources:
  jobs:
    test_job:
      name: Test Job
""")

        result = validate_databricks_bundle(bundle_path)

        assert isinstance(result, dict)
        assert "bundle" in result
        assert result["bundle"]["name"] == "test-bundle"

    def test_missing_file(self, tmp_path):
        """Test error when databricks.yml doesn't exist."""
        bundle_path = tmp_path / "databricks.yml"

        with pytest.raises(FileNotFoundError) as exc_info:
            validate_databricks_bundle(bundle_path)

        assert "not found" in str(exc_info.value).lower()
        assert str(bundle_path) in str(exc_info.value)

    def test_directory_instead_of_file(self, tmp_path):
        """Test error when databricks.yml is a directory."""
        bundle_path = tmp_path / "databricks.yml"
        bundle_path.mkdir()

        with pytest.raises(ValidationError) as exc_info:
            validate_databricks_bundle(bundle_path)

        assert "not a file" in str(exc_info.value).lower()

    def test_invalid_yaml_syntax(self, tmp_path):
        """Test error on invalid YAML syntax."""
        bundle_path = tmp_path / "databricks.yml"
        bundle_path.write_text("""
bundle:
  name: test
  invalid: [unclosed array
""")

        with pytest.raises(InvalidYAMLError) as exc_info:
            validate_databricks_bundle(bundle_path)

        assert "invalid yaml syntax" in str(exc_info.value).lower()

    def test_empty_file(self, tmp_path):
        """Test error when databricks.yml is empty."""
        bundle_path = tmp_path / "databricks.yml"
        bundle_path.write_text("")

        with pytest.raises(ValidationError) as exc_info:
            validate_databricks_bundle(bundle_path)

        assert "empty" in str(exc_info.value).lower()

    def test_non_dict_content(self, tmp_path):
        """Test error when YAML root is not a dictionary."""
        bundle_path = tmp_path / "databricks.yml"
        bundle_path.write_text("- item1\n- item2")

        with pytest.raises(ValidationError) as exc_info:
            validate_databricks_bundle(bundle_path)

        assert "mapping" in str(exc_info.value).lower()

    def test_unicode_content(self, tmp_path):
        """Test handling of unicode characters."""
        bundle_path = tmp_path / "databricks.yml"
        bundle_path.write_text("""
bundle:
  name: test-bundle-€
  description: "Coûts estimés"
""", encoding='utf-8')

        result = validate_databricks_bundle(bundle_path)

        assert result["bundle"]["name"] == "test-bundle-€"
        assert result["bundle"]["description"] == "Coûts estimés"


class TestValidateEstimationConfig:
    """Tests for validate_estimation_config function."""

    def test_valid_estimation_config(self, tmp_path):
        """Test validation of a valid estimation.yml file."""
        estimation_path = tmp_path / "estimation.yml"
        estimation_path.write_text("""
assumptions:
  autoscaling_avg_workers: 0.6
  spot_discount: 0.6
""")

        result = validate_estimation_config(estimation_path)

        assert isinstance(result, dict)
        assert "assumptions" in result

    def test_missing_file_returns_none(self, tmp_path):
        """Test that missing estimation.yml returns None (it's optional)."""
        estimation_path = tmp_path / "estimation.yml"

        result = validate_estimation_config(estimation_path)

        assert result is None

    def test_none_path_returns_none(self):
        """Test that None path returns None."""
        result = validate_estimation_config(None)

        assert result is None

    def test_directory_instead_of_file(self, tmp_path):
        """Test error when estimation.yml is a directory."""
        estimation_path = tmp_path / "estimation.yml"
        estimation_path.mkdir()

        with pytest.raises(ValidationError) as exc_info:
            validate_estimation_config(estimation_path)

        assert "not a file" in str(exc_info.value).lower()

    def test_invalid_yaml_syntax(self, tmp_path):
        """Test error on invalid YAML syntax."""
        estimation_path = tmp_path / "estimation.yml"
        estimation_path.write_text("""
assumptions:
  invalid: {unclosed dict
""")

        with pytest.raises(InvalidYAMLError) as exc_info:
            validate_estimation_config(estimation_path)

        assert "invalid yaml syntax" in str(exc_info.value).lower()

    def test_empty_file_returns_none(self, tmp_path):
        """Test that empty estimation.yml returns None."""
        estimation_path = tmp_path / "estimation.yml"
        estimation_path.write_text("")

        result = validate_estimation_config(estimation_path)

        assert result is None

    def test_non_dict_content(self, tmp_path):
        """Test error when YAML root is not a dictionary."""
        estimation_path = tmp_path / "estimation.yml"
        estimation_path.write_text("- item1\n- item2")

        with pytest.raises(ValidationError) as exc_info:
            validate_estimation_config(estimation_path)

        assert "mapping" in str(exc_info.value).lower()


class TestValidateInputs:
    """Tests for validate_inputs function."""

    def test_both_files_valid(self, tmp_path):
        """Test validation when both files are present and valid."""
        bundle_path = tmp_path / "databricks.yml"
        bundle_path.write_text("""
bundle:
  name: test-bundle
""")

        estimation_path = tmp_path / "estimation.yml"
        estimation_path.write_text("""
assumptions:
  autoscaling_avg_workers: 0.6
""")

        bundle_config, estimation_config = validate_inputs(tmp_path)

        assert isinstance(bundle_config, dict)
        assert bundle_config["bundle"]["name"] == "test-bundle"
        assert isinstance(estimation_config, dict)
        assert estimation_config["assumptions"]["autoscaling_avg_workers"] == 0.6

    def test_only_bundle_file(self, tmp_path):
        """Test validation when only databricks.yml is present."""
        bundle_path = tmp_path / "databricks.yml"
        bundle_path.write_text("""
bundle:
  name: test-bundle
""")

        bundle_config, estimation_config = validate_inputs(tmp_path)

        assert isinstance(bundle_config, dict)
        assert estimation_config is None

    def test_missing_bundle_file(self, tmp_path):
        """Test error when databricks.yml is missing."""
        with pytest.raises(FileNotFoundError):
            validate_inputs(tmp_path)

    def test_custom_filenames(self, tmp_path):
        """Test validation with custom filenames."""
        bundle_path = tmp_path / "custom-bundle.yml"
        bundle_path.write_text("""
bundle:
  name: test-bundle
""")

        estimation_path = tmp_path / "custom-estimation.yml"
        estimation_path.write_text("""
assumptions:
  spot_discount: 0.7
""")

        bundle_config, estimation_config = validate_inputs(
            tmp_path,
            bundle_filename="custom-bundle.yml",
            estimation_filename="custom-estimation.yml"
        )

        assert isinstance(bundle_config, dict)
        assert isinstance(estimation_config, dict)
        assert estimation_config["assumptions"]["spot_discount"] == 0.7

    def test_invalid_bundle_propagates_error(self, tmp_path):
        """Test that bundle validation errors propagate."""
        bundle_path = tmp_path / "databricks.yml"
        bundle_path.write_text("invalid: [yaml")

        with pytest.raises(InvalidYAMLError):
            validate_inputs(tmp_path)

    def test_invalid_estimation_propagates_error(self, tmp_path):
        """Test that estimation validation errors propagate."""
        bundle_path = tmp_path / "databricks.yml"
        bundle_path.write_text("""
bundle:
  name: test-bundle
""")

        estimation_path = tmp_path / "estimation.yml"
        estimation_path.write_text("invalid: {yaml")

        with pytest.raises(InvalidYAMLError):
            validate_inputs(tmp_path)
