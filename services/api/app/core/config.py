"""Application configuration loaded from environment variables."""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed runtime settings. Never embed real credentials here."""

    model_config = SettingsConfigDict(
        env_file=("../../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    civilai_env: str = "development"
    civilai_log_level: str = "INFO"
    civilai_secret_key: str = "CHANGE_ME_GENERATE_RANDOM_SECRET"
    civilai_access_token_expire_minutes: int = 60
    civilai_allowed_origins: str = "http://localhost:5173"

    database_url: str = "postgresql+psycopg://civilai:CHANGE_ME_LOCAL_DB_PASSWORD@localhost:5432/civilai"

    civilai_storage_root: str = "d:/CivilAI/data/artifacts"
    civilai_max_upload_mb: int = Field(default=50, ge=1, le=500)

    civilai_opensees_worker_url: str = ""
    civilai_photogrammetry_worker_url: str = ""
    civilai_llm_enabled: bool = False
    civilai_llm_provider: str = ""
    civilai_llm_api_key: str = ""

    @property
    def allowed_origins_list(self) -> list[str]:
        return [o.strip() for o in self.civilai_allowed_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
