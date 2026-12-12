from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    app_host: str = "127.0.0.1"
    app_port: int = 8088
    app_version: str = "0.3.0"
    app_timezone: str = "Asia/Ho_Chi_Minh"
    frontend_origin: str = "http://127.0.0.1:5178"

    database_url: str = ""
    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5435
    postgres_user: str = "btmaillens"
    postgres_password: str = ""
    postgres_db: str = "btmaillens"

    session_secret_key: str = ""
    internal_service_token: str = ""
    token_encryption_key: str = ""
    bootstrap_local_session_enabled: bool = False
    cookie_secure: bool = False

    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://127.0.0.1:8088/api/v1/auth/google/callback"

    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    llm_provider: str = "auto"
    llm_timeout_seconds: int = 60
    daily_llm_limit: int = 50
    sync_batch_size: int = 50
    sync_source_default: str = "gmail"
    worker_enabled: bool = False
    worker_poll_seconds: float = 3.0
    body_retention_days: int = 7
    metadata_retention_days: int = 30

    def resolved_database_url(self) -> str:
        if self.database_url.strip():
            return self.database_url.strip()
        if not self.postgres_password.strip():
            msg = "Database credentials are not configured (set DATABASE_URL or POSTGRES_PASSWORD)."
            raise RuntimeError(msg)
        return URL.create(
            drivername="postgresql+psycopg",
            username=self.postgres_user,
            password=self.postgres_password,
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        ).render_as_string(hide_password=False)


def get_settings() -> Settings:
    return Settings()
