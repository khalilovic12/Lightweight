"""Tests for YAML loader (validation.py)."""

import pytest

from finowl.ingestion.bundle_reader import validate_databricks_bundle
from finowl.domain.exceptions import BundleFileNotFoundError, InvalidYAMLError


class TestValidateDatabricksBundle:
    """Tests for validate_databricks_bundle — minimal YAML loader."""

    def test_valid_bundle(self, tmp_path):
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
        assert result["bundle"]["name"] == "test-bundle"

    def test_missing_file_raises(self, tmp_path):
        bundle_path = tmp_path / "databricks.yml"
        with pytest.raises(BundleFileNotFoundError):
            validate_databricks_bundle(bundle_path)

    def test_invalid_yaml_syntax(self, tmp_path):
        bundle_path = tmp_path / "databricks.yml"
        bundle_path.write_text("bundle:\n  name: test\n  invalid: [unclosed array\n")
        with pytest.raises(InvalidYAMLError) as exc_info:
            validate_databricks_bundle(bundle_path)
        assert "invalid yaml syntax" in str(exc_info.value).lower()

    def test_empty_file_returns_empty_dict(self, tmp_path):
        """Empty file is no longer an error — structural validation is done by databricks CLI."""
        bundle_path = tmp_path / "databricks.yml"
        bundle_path.write_text("")
        result = validate_databricks_bundle(bundle_path)
        assert result == {}

    def test_unicode_content(self, tmp_path):
        bundle_path = tmp_path / "databricks.yml"
        bundle_path.write_text("""
bundle:
  name: test-bundle-€
  description: "Coûts estimés"
""", encoding='utf-8')
        result = validate_databricks_bundle(bundle_path)
        assert result["bundle"]["name"] == "test-bundle-€"
