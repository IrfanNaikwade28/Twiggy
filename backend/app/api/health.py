"""Health and database connectivity endpoints."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.db import get_db
from app.core.migrations import database_status
from app.schemas.health import DatabaseStatus, HealthResponse

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    """Liveness probe: the process is up and serving requests."""
    return HealthResponse(status="ok", environment=settings.environment)


@router.get("/health/db", response_model=DatabaseStatus)
def health_db(db: Session = Depends(get_db)) -> DatabaseStatus:
    """Readiness probe: the backend can reach PostgreSQL.

    Returns 503 so orchestrators (Render) treat an unreachable database
    as a failing instance.
    """
    try:
        db.execute(text("SELECT 1"))
        report = database_status(db.get_bind())
    except Exception as exc:  # noqa: BLE001 - surface any driver error as 503
        raise HTTPException(
            status_code=503, detail=f"database unavailable: {exc.__class__.__name__}"
        ) from exc
    return DatabaseStatus(**report)
