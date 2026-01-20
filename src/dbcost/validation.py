"""Input validation for dbcost."""

from pathlib import Path
from typing import Optional

import yaml

from dbcost.exceptions import FileNotFoundError, InvalidYAMLError, ValidationError


def validate_databricks_bundle(bundle_path: Path) -> dict:
    """Validate and load databricks.yml file.

    Args:
        bundle_path: Path to databricks.yml file

    Returns:
        Parsed YAML content as dictionary

    Raises:
        FileNotFoundError: If databricks.yml doesn't exist
        InvalidYAMLError: If YAML syntax is invalid
        ValidationError: If file is empty or malformed
    """
    if not bundle_path.exists():
        raise FileNotFoundError(
            f"databricks.yml not found at {bundle_path}\n"
            f"Please ensure you're running dbcost in a directory with a databricks.yml file."
        )

    if not bundle_path.is_file():
        raise ValidationError(
            f"{bundle_path} is not a file.\n"
            f"Expected databricks.yml to be a regular file."
        )

    try:
        with open(bundle_path, 'r', encoding='utf-8') as f:
            content = yaml.safe_load(f)
    except yaml.YAMLError as e:
        raise InvalidYAMLError(
            f"Invalid YAML syntax in {bundle_path}:\n{str(e)}\n"
            f"Please check your databricks.yml file for syntax errors."
        )
    except Exception as e:
        raise ValidationError(
            f"Failed to read {bundle_path}: {str(e)}"
        )

    if content is None:
        raise ValidationError(
            f"{bundle_path} is empty.\n"
            f"Expected valid Databricks Asset Bundle configuration."
        )

    if not isinstance(content, dict):
        raise ValidationError(
            f"{bundle_path} must contain a YAML mapping at the root level.\n"
            f"Got {type(content).__name__} instead."
        )

    return content


def validate_estimation_config(estimation_path: Optional[Path]) -> Optional[dict]:
    """Validate and load estimation.yml file if it exists.

    Args:
        estimation_path: Path to estimation.yml file (optional)

    Returns:
        Parsed YAML content as dictionary, or None if file doesn't exist

    Raises:
        InvalidYAMLError: If YAML syntax is invalid
        ValidationError: If file exists but is malformed
    """
    if estimation_path is None or not estimation_path.exists():
        return None

    if not estimation_path.is_file():
        raise ValidationError(
            f"{estimation_path} is not a file.\n"
            f"Expected estimation.yml to be a regular file."
        )

    try:
        with open(estimation_path, 'r', encoding='utf-8') as f:
            content = yaml.safe_load(f)
    except yaml.YAMLError as e:
        raise InvalidYAMLError(
            f"Invalid YAML syntax in {estimation_path}:\n{str(e)}\n"
            f"Please check your estimation.yml file for syntax errors."
        )
    except Exception as e:
        raise ValidationError(
            f"Failed to read {estimation_path}: {str(e)}"
        )

    if content is None:
        return None

    if not isinstance(content, dict):
        raise ValidationError(
            f"{estimation_path} must contain a YAML mapping at the root level.\n"
            f"Got {type(content).__name__} instead."
        )

    return content


def validate_inputs(
    bundle_dir: Path,
    bundle_filename: str = "databricks.yml",
    estimation_filename: str = "estimation.yml"
) -> tuple[dict, Optional[dict]]:
    """Validate all input files for dbcost.

    Args:
        bundle_dir: Directory containing the bundle files
        bundle_filename: Name of the Databricks bundle file (default: databricks.yml)
        estimation_filename: Name of the estimation config file (default: estimation.yml)

    Returns:
        Tuple of (bundle_config, estimation_config)
        estimation_config will be None if file doesn't exist

    Raises:
        FileNotFoundError: If databricks.yml doesn't exist
        InvalidYAMLError: If any YAML file has invalid syntax
        ValidationError: If any file validation fails
    """
    bundle_path = bundle_dir / bundle_filename
    estimation_path = bundle_dir / estimation_filename

    bundle_config = validate_databricks_bundle(bundle_path)
    estimation_config = validate_estimation_config(estimation_path)

    return bundle_config, estimation_config