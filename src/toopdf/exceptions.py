"""Custom exceptions for Toopdf."""


class ToopdfError(Exception):
    """Base exception for all Toopdf errors."""


class CSRFNotFoundError(ToopdfError):
    """CSRF token could not be extracted from page."""


class APIError(ToopdfError):
    """API returned an error response."""


class RateLimitError(ToopdfError):
    """Rate limit exceeded."""


class FileTooLargeError(ToopdfError):
    """File exceeds the maximum allowed size."""


class InvalidToolError(ToopdfError):
    """Invalid tool name provided."""


class InvalidLanguageError(ToopdfError):
    """Invalid language code provided."""


class UploadError(ToopdfError):
    """File upload failed."""


class ConfigError(ToopdfError):
    """Configuration error."""
