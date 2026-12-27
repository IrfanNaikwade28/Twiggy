"""Shared FastAPI dependencies."""

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.models import User, UserProfile
from app.services import auth as auth_service

# auto_error=False: we produce our own consistent 401 responses (with a
# WWW-Authenticate header) instead of the framework's default.
bearer_scheme = HTTPBearer(
    auto_error=False,
    scheme_name="BearerToken",
    description="Bearer token issued by /api/eval/token or /api/auth/login.",
)

_AUTH_HEADERS = {"WWW-Authenticate": "Bearer"}


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    """Resolve the authenticated user from a validated bearer token.

    Raises 401 for missing, malformed, unknown, revoked or expired tokens.
    The user identity comes exclusively from the token — never from the
    request body or query parameters.
    """
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=401,
            detail="missing bearer token",
            headers=_AUTH_HEADERS,
        )
    try:
        return auth_service.authenticate(db, credentials.credentials)
    except auth_service.AuthError as exc:
        raise HTTPException(
            status_code=exc.status_code, detail=exc.detail, headers=_AUTH_HEADERS
        ) from exc


def get_current_profile(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserProfile:
    """The authenticated user's profile (404 if the user has none)."""
    profile = auth_service.get_profile(db, user.id)
    if profile is None:
        raise HTTPException(status_code=404, detail="profile not found")
    return profile


def http_exception_from(exc: Exception) -> HTTPException:
    """Convert a service-layer error (CommerceError/AuthError) into an
    HTTPException, preserving its status code and structured detail."""
    return HTTPException(
        status_code=getattr(exc, "status_code", 500),
        detail=getattr(exc, "detail", "internal error"),
    )
