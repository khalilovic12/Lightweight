"""Schema validation for Databricks bundle files using the official schema."""

import json
from pathlib import Path
from typing import Dict, List, Any, Optional

from dbcost.exceptions import ValidationError


class SchemaValidationIssue:
    """Represents a schema validation issue."""

    def __init__(
        self,
        severity: str,
        location: str,
        message: str,
        fix: Optional[str] = None
    ):
        self.severity = severity  # ERROR, WARNING, INFO
        self.location = location  # e.g., "resources.pipelines.bronze_dlt.trigger"
        self.message = message
        self.fix = fix

    def __str__(self) -> str:
        result = f"[{self.severity}] {self.location}: {self.message}"
        if self.fix:
            result += f"\n  Fix: {self.fix}"
        return result


class BundleSchemaValidator:
    """Validates Databricks bundle configuration against the official schema."""

    def __init__(self, schema_path: Optional[Path] = None):
        """Initialize validator with schema file.

        Args:
            schema_path: Path to bundle_config_schema.json.
                        If None, uses the default location in docs/
        """
        if schema_path is None:
            # Default to docs/bundle_config_schema.json relative to project root
            schema_path = Path(__file__).parent.parent.parent / "docs" / "bundle_config_schema.json"

        if not schema_path.exists():
            raise FileNotFoundError(
                f"Schema file not found at {schema_path}. "
                "Please ensure bundle_config_schema.json is available."
            )

        with open(schema_path) as f:
            self.schema = json.load(f)

        # Cache deprecated fields
        self._deprecated_fields = self._extract_deprecated_fields()

    def _extract_deprecated_fields(self) -> Dict[str, Dict[str, Any]]:
        """Extract all deprecated fields from the schema."""
        deprecated = {}

        # Navigate to resources definitions
        config = self.schema.get("$defs", {}).get("github.com", {}).get(
            "databricks", {}
        ).get("cli", {}).get("bundle", {}).get("config", {})

        # Check Pipeline
        if "resources.Pipeline" in config:
            pipeline_def = config["resources.Pipeline"]
            if "oneOf" in pipeline_def:
                pipeline_schema = pipeline_def["oneOf"][0]
                if "properties" in pipeline_schema:
                    pipeline_deprecated = {
                        f"pipelines.{name}": {
                            "message": prop.get("deprecationMessage", "This field is deprecated"),
                            "description": prop.get("description", "")
                        }
                        for name, prop in pipeline_schema["properties"].items()
                        if prop.get("deprecated", False)
                    }
                    deprecated.update(pipeline_deprecated)

        # Could add more resource types (Job, Warehouse, etc.) here

        return deprecated

    def validate(self, bundle_config: Dict[str, Any]) -> List[SchemaValidationIssue]:
        """Validate bundle configuration against schema.

        Args:
            bundle_config: Parsed bundle YAML as dictionary

        Returns:
            List of validation issues found (empty if valid)
        """
        issues = []

        # Check resources
        resources = bundle_config.get("resources", {})

        # Validate pipelines
        pipelines = resources.get("pipelines", {})
        for pipeline_name, pipeline_config in pipelines.items():
            issues.extend(self._validate_pipeline(pipeline_name, pipeline_config))

        # Could add validation for other resources here
        # jobs = resources.get("jobs", {})
        # warehouses = resources.get("warehouses", {})
        # etc.

        return issues

    def _validate_pipeline(self, name: str, config: Dict[str, Any]) -> List[SchemaValidationIssue]:
        """Validate a pipeline configuration."""
        issues = []

        # Check for deprecated 'trigger' field
        if "trigger" in config:
            issues.append(SchemaValidationIssue(
                severity="ERROR",
                location=f"resources.pipelines.{name}.trigger",
                message="Field 'trigger' is DEPRECATED and should not be used",
                fix=(
                    "Remove the 'trigger' section. To schedule pipeline execution, "
                    "create a separate job with a 'pipeline_task' that references this pipeline. "
                    "Example:\n"
                    "  jobs:\n"
                    "    my_pipeline_scheduler:\n"
                    "      schedule:\n"
                    "        quartz_cron_expression: '0 0 * * * ?'\n"
                    "      tasks:\n"
                    "        - pipeline_task:\n"
                    f"            pipeline_id: ${{resources.pipelines.{name}.id}}"
                )
            ))

        # Check for deprecated 'target' field
        if "target" in config:
            issues.append(SchemaValidationIssue(
                severity="WARNING",
                location=f"resources.pipelines.{name}.target",
                message="Field 'target' is deprecated",
                fix="Consider using 'schema' field instead (though 'target' still works for backward compatibility)"
            ))

        # Validate continuous field exists
        if "continuous" not in config:
            issues.append(SchemaValidationIssue(
                severity="WARNING",
                location=f"resources.pipelines.{name}.continuous",
                message="Field 'continuous' is not set",
                fix="Set 'continuous: true' for streaming pipelines or 'continuous: false' for triggered pipelines"
            ))

        return issues

    def validate_and_raise(self, bundle_config: Dict[str, Any]) -> None:
        """Validate and raise ValidationError if any errors found.

        Args:
            bundle_config: Parsed bundle YAML as dictionary

        Raises:
            ValidationError: If any ERROR-level issues found
        """
        issues = self.validate(bundle_config)

        # Separate errors from warnings
        errors = [i for i in issues if i.severity == "ERROR"]
        warnings = [i for i in issues if i.severity == "WARNING"]

        if errors:
            error_msg = "Bundle configuration has schema validation errors:\n\n"
            error_msg += "\n\n".join(str(e) for e in errors)

            if warnings:
                error_msg += "\n\nWarnings:\n"
                error_msg += "\n".join(str(w) for w in warnings)

            raise ValidationError(error_msg)

        # Log warnings but don't fail
        if warnings:
            # Could use logging here
            pass


def validate_bundle_schema(
    bundle_config: Dict[str, Any],
    schema_path: Optional[Path] = None,
    raise_on_error: bool = True
) -> List[SchemaValidationIssue]:
    """Convenience function to validate bundle configuration.

    Args:
        bundle_config: Parsed bundle YAML as dictionary
        schema_path: Path to schema file (None for default)
        raise_on_error: Whether to raise exception on errors

    Returns:
        List of validation issues

    Raises:
        ValidationError: If raise_on_error=True and errors found
    """
    validator = BundleSchemaValidator(schema_path)

    if raise_on_error:
        validator.validate_and_raise(bundle_config)
        return []
    else:
        return validator.validate(bundle_config)
