from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    environment: str = "development"
    database_url: str = "postgresql+psycopg://codeintel:codeintel@127.0.0.1:5440/codeintel"
    redis_url: str = "redis://127.0.0.1:6390/0"
    github_token: SecretStr = SecretStr("")
    # Any service with OpenAI's chat API works; without a key, nothing is ever sent.
    groq_api_key: SecretStr = SecretStr("")
    ai_base_url: str = "https://api.groq.com/openai/v1/"
    ai_model: str = "openai/gpt-oss-120b"
    allowed_hosts: list[str] = ["localhost", "127.0.0.1"]

    max_file_bytes: int = 1_000_000
    max_repo_bytes: int = 200_000_000  # total size of the files we analyse
    max_files: int = 20_000  # files outside ignored directories
    max_archive_bytes: int = 200_000_000  # compressed download
    max_unpacked_bytes: int = 2_000_000_000  # decompression-bomb guard
    scan_timeout_seconds: int = 600
    stale_run_seconds: int = 900
    max_active_runs: int = 3
    max_scan_attempts: int = 3
    kept_scans: int = Field(2, ge=1)  # completed scans of each branch; older ones are deleted

    # Added to the built-in ignore rules, e.g. EXTRA_IGNORED_DIRS='["fixtures"]'
    extra_ignored_dirs: list[str] = []


@lru_cache
def get_settings() -> Settings:
    return Settings()
