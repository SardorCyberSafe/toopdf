"""Configuration management for Toopdf.

Loads from environment variables with TOOPDF_ prefix.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class ToopdfConfig:
    """Configuration model for Toopdf."""

    base_url: str = field(default_factory=lambda: os.getenv("TOOPDF_BASE_URL", "https://deftpdf.com"))
    max_file_size_mb: int = field(default_factory=lambda: int(os.getenv("TOOPDF_MAX_FILE_SIZE_MB", "50")))
    rate_limit_per_minute: int = field(default_factory=lambda: int(os.getenv("TOOPDF_RATE_LIMIT_PER_MINUTE", "10")))
    log_level: str = field(default_factory=lambda: os.getenv("TOOPDF_LOG_LEVEL", "INFO"))
    cookie_encrypt_key: str = field(default_factory=lambda: os.getenv("TOOPDF_COOKIE_ENCRYPT_KEY", ""))
