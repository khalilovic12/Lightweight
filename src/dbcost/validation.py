"""YAML loader for dbcost. Structural validation is handled by `databricks bundle validate`."""

from pathlib import Path

import yaml

from dbcost.exceptions import FileNotFoundError, InvalidYAMLError


def validate_databricks_bundle(bundle_path: Path) -> dict:
    """Load databricks.yml and parse it as YAML.

    Structural and schema validation is delegated to `databricks bundle validate`.
    This function only handles I/O and YAML syntax errors.

    Args:
        bundle_path: Path to databricks.yml file

    Returns:
        Parsed YAML content as dictionary

    Raises:
        FileNotFoundError: If the file cannot be opened
        InvalidYAMLError: If YAML syntax is invalid
    """
    try:
        with open(bundle_path, 'r', encoding='utf-8') as f:
            return yaml.safe_load(f) or {}
    except OSError as e:
        raise FileNotFoundError(str(e)) from e
    except yaml.YAMLError as e:
        raise InvalidYAMLError(
            f"Invalid YAML syntax in {bundle_path}:\n{str(e)}"
        ) from e