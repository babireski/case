"""API settings, read from environment variables.

The defaults are meant for local development only. Real values for the
signing key and the administrator credentials must come from the environment
(see .env.example).
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configuration of the API. Each field is read from the variable of the same name."""

    model_config = SettingsConfigDict(case_sensitive=False, extra="ignore")

    mongo_uri: str = "mongodb://localhost:27017/telemetry"
    jwt_secret: SecretStr = SecretStr("change-me")
    admin_user: str = "admin"
    admin_password: SecretStr = SecretStr("change-me")
    token_minutes: int = 60
    parameters_file: str = "config/parameters.json"


@lru_cache
def get_settings() -> Settings:
    """Return the settings of the process, read once."""
    return Settings()
