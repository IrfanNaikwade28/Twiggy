"""Application settings loaded from environment variables and .env files."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/app/core/config.py -> parents: [core, app, backend, repo_root]
REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_RESOURCE_DIR = REPO_ROOT / "resource"


class Settings(BaseSettings):
    """Runtime configuration for the Twiggy Genie backend."""

    model_config = SettingsConfigDict(
        env_file=(".env", str(REPO_ROOT / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # core
    environment: str = "development"
    auto_create_tables: bool = True
    database_url: str = "postgresql+psycopg://twiggy:twiggy@localhost:5432/twiggy"
    resource_dir: Path = DEFAULT_RESOURCE_DIR

    # auth (Phase 2)
    access_token_expire_minutes: int = 1440

    # commerce (Phase 3)
    # Average travel speed for ETA estimates, in km/h (configurable).
    delivery_speed_kmh: float = Field(default=20.0, gt=0)
    # How long an order confirmation stays valid.
    confirmation_ttl_minutes: int = Field(default=10, ge=1)
    # Minutes the simulated order lifecycle spends in each stage.
    order_stage_minutes: int = Field(default=5, ge=1)
    # Orders above this amount are flagged for an extra confirmation ask.
    high_value_threshold: float = Field(default=2000.0, gt=0)

    # ai (Phase 5)
    gemini_api_key: str = ""
    # Must support function calling + streaming. The default matches the
    # current Google AI recommendation for new projects; override per
    # environment (the model list is available from the Gemini API).
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_temperature: float = Field(default=0.4, ge=0.0, le=2.0)
    # Agent safety: maximum tool-execution rounds per user message.
    agent_max_tool_rounds: int = Field(default=8, ge=1, le=50)
    # Per-request Gemini timeout in seconds.
    agent_request_timeout: float = Field(default=60.0, gt=0)
    # Bounded conversation history forwarded to the model.
    chat_history_max_messages: int = Field(default=40, ge=4, le=200)
    # Optional override for the MCP endpoint the agent connects to
    # (empty = derive from the incoming chat request's origin).
    mcp_base_url: str = ""

    # mcp (Phase 4)
    # Hostnames/origins allowed to reach /mcp. Empty (the default) keeps the
    # SDK's localhost-only transport security; set these when deploying behind
    # a real hostname, otherwise every request is rejected with 421.
    mcp_allowed_hosts: list[str] = []
    mcp_allowed_origins: list[str] = []

    # cors
    frontend_url: str = "http://localhost:5173"


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()


settings = get_settings()
