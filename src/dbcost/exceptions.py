"""Custom exceptions for dbcost."""


class DbcostError(Exception):
    """Base exception for all dbcost errors."""
    pass


class FileNotFoundError(DbcostError):
    """Raised when a required file is not found."""
    pass


class InvalidYAMLError(DbcostError):
    """Raised when a YAML file has invalid syntax."""
    pass


class ValidationError(DbcostError):
    """Raised when file validation fails."""
    pass


class ScraperError(DbcostError):
    """Base exception for web scraping errors."""
    pass


class NetworkError(ScraperError):
    """Raised when network connectivity issues occur during scraping."""
    pass


class PageLoadError(ScraperError):
    """Raised when a page fails to load or times out."""
    pass


class ExtractionError(ScraperError):
    """Raised when data extraction from page fails."""
    pass
