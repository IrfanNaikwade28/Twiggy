"""Health endpoint schemas."""

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    """Liveness response."""

    status: str = Field(description="'ok' when the process is running")
    environment: str
    service: str = "twiggy-genie-backend"


class DatabaseStatus(BaseModel):
    """Readiness response for database connectivity."""

    connected: bool
    server_version: str | None = None
    tables: int | None = Field(default=None, description="Number of tables visible")
    checked_at: str | None = None
