"""Authentication endpoints: evaluation token, signup, login, logout."""

from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from app.api.deps import bearer_scheme
from app.core.db import get_db
from app.schemas.auth import (
    EvalTokenRequest,
    LoginRequest,
    MessageResponse,
    SignupRequest,
    TokenResponse,
)
from app.services import auth as auth_service

router = APIRouter(prefix="/api", tags=["auth"])

_AUTH_HEADERS = {"WWW-Authenticate": "Bearer"}


def _as_http_error(exc: auth_service.AuthError) -> HTTPException:
    headers = _AUTH_HEADERS if exc.status_code == 401 else None
    return HTTPException(status_code=exc.status_code, detail=exc.detail, headers=headers)


@router.post(
    "/eval/token",
    response_model=TokenResponse,
    summary="Create an evaluation token",
)
def create_eval_token(
    payload: EvalTokenRequest, db: Session = Depends(get_db)
) -> TokenResponse:
    """Create a fresh evaluation user with the given profile and return a
    Bearer token for it.

    A new user is created for every successful request. Only a hash of the
    token is stored; the raw token appears in this response exactly once.
    """
    raw = auth_service.create_eval_user(
        db,
        diet=payload.diet,
        allergens=payload.allergens,
        city=payload.city,
        budget=payload.budget,
    )
    return TokenResponse(token=raw)


@router.post("/auth/signup", response_model=TokenResponse, summary="Sign up")
def signup(payload: SignupRequest, db: Session = Depends(get_db)) -> TokenResponse:
    """Register a new user (email + password + profile) and return a
    session token. Passwords are stored as bcrypt hashes only."""
    try:
        raw = auth_service.signup(db, payload)
    except auth_service.AuthError as exc:
        raise _as_http_error(exc) from exc
    return TokenResponse(token=raw)


@router.post("/auth/login", response_model=TokenResponse, summary="Log in")
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> TokenResponse:
    """Verify credentials and return a new session token."""
    try:
        raw = auth_service.login(db, email=str(payload.email), password=payload.password)
    except auth_service.AuthError as exc:
        raise _as_http_error(exc) from exc
    return TokenResponse(token=raw)


@router.post("/auth/logout", response_model=MessageResponse, summary="Log out")
def logout(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> MessageResponse:
    """Revoke the presented token. Revocation is effective immediately:
    any later request with the same token fails with 401."""
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=401, detail="missing bearer token", headers=_AUTH_HEADERS
        )
    try:
        auth_service.logout(db, credentials.credentials)
    except auth_service.AuthError as exc:
        raise _as_http_error(exc) from exc
    return MessageResponse(message="logged out")
