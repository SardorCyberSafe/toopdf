"""Configuration management for Toopdf.

Uses pydantic-settings to load config from environment variables and .env files.
"""

from pydantic_settings import BaseSettings


class ToopdfConfig(BaseSettings):
    """Configuration model for Toopdf.

    Loads from environment variables with TOOPDF_ prefix,
    or from a .env file in the current directory.
    """

    base_url: str = "https://api.example.com"
    max_file_size_mb: int = 50
    rate_limit_per_minute: int = 10
    log_level: str = "INFO"
    cookie_encrypt_key: str = ""

    model_config = {"env_prefix": "TOOPDF_", "env_file": ".env"}
