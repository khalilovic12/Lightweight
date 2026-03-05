"""Custom exceptions for dbcost — full consolidated hierarchy."""


class DbcostError(Exception):
    """Base exception for all dbcost errors."""
    pass


class BundleFileNotFoundError(DbcostError):
    """Raised when a required bundle file is not found."""
    pass


class InvalidYAMLError(DbcostError):
    """Raised when a YAML file has invalid syntax."""
    pass


class ValidationError(DbcostError):
    """Raised when resource parsing fails."""
    pass


class TerraformNotFoundError(DbcostError):
    """Raised when the terraform binary or bundle terraform directory is missing."""
    pass


class TerraformError(DbcostError):
    """Raised when a terraform command exits with a non-zero status."""
    pass


class BundleCliNotFoundError(DbcostError):
    """Raised when the databricks CLI binary is not found on PATH."""
    pass


class BundleRefreshError(DbcostError):
    """Raised when 'databricks bundle plan' exits with a non-zero status."""
    pass


class GuardrailsConfigError(DbcostError):
    """Raised when the guardrails config file is missing or invalid."""
    pass
