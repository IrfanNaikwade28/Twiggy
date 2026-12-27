"""Authentication and profile business logic.

All identity checks happen here against the database: a token is only
accepted if its stored hash exists, is not revoked and has not expired.
Routes never trust user IDs from requests — the user always comes from the
validated token.
"""

import logging
from datetime import timedelta
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import generate_token, hash_password, hash_token, verify_password
from app.models import AuthToken, User, UserProfile, utcnow
from app.models.base import ensure_utc
from app.schemas.auth import ProfileUpdate, SignupRequest

logger = logging.getLogger(__name__)


class AuthError(Exception):
    """Authentication/authorization failure carrying an HTTP status code."""

    def __init__(self, detail: str, status_code: int = 401):
        self.detail = detail
        self.status_code = status_code
        super().__init__(detail)


def _issue_token(db: Session, user: User, kind: str) -> str:
    """Create a token row for the user and return the raw token (once)."""
    raw = generate_token()
    db.add(
        AuthToken(
            user_id=user.id,
            token_hash=hash_token(raw),
            kind=kind,
            expires_at=utcnow()
            + timedelta(minutes=settings.access_token_expire_minutes),
        )
    )
    return raw


def create_eval_user(
    db: Session,
    *,
    diet: str,
    allergens: list[str],
    city: str,
    budget: float,
) -> str:
    """Create a fresh evaluation user + profile and return a bearer token."""
    user = User(
        email=f"eval-{uuid4().hex}@twiggy.eval",
        password_hash=None,
        is_eval_user=True,
    )
    db.add(user)
    db.flush()  # obtain user.id before creating the profile
    db.add(
        UserProfile(
            user_id=user.id,
            diet=diet,
            allergens=allergens,
            city=city,
            budget=budget,
        )
    )
    raw = _issue_token(db, user, "eval")
    db.commit()
    logger.info("Created evaluation user id=%s", user.id)
    return raw


def signup(db: Session, payload: SignupRequest) -> str:
    """Register a new user with a profile and return a session token."""
    user = User(
        email=str(payload.email).lower(),
        password_hash=hash_password(payload.password),
        is_eval_user=False,
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise AuthError("email is already registered", status_code=409) from exc

    db.add(
        UserProfile(
            user_id=user.id,
            diet=payload.diet,
            allergens=payload.allergens,
            city=payload.city,
            budget=payload.budget,
            address=payload.address,
        )
    )
    raw = _issue_token(db, user, "session")
    db.commit()
    return raw


def login(db: Session, *, email: str, password: str) -> str:
    """Verify credentials and return a new session token."""
    user = db.scalar(select(User).where(User.email == email.lower()))
    if user is None:
        # Burn equivalent time so email existence cannot be guessed by timing.
        verify_password(password, None)
        raise AuthError("invalid email or password")
    if not verify_password(password, user.password_hash):
        raise AuthError("invalid email or password")

    user.last_login_at = utcnow()
    raw = _issue_token(db, user, "session")
    db.commit()
    return raw


def _find_valid_token(db: Session, raw: str) -> AuthToken:
    """Resolve a raw bearer token to its row, or raise AuthError (401)."""
    if not raw:
        raise AuthError("missing bearer token")
    token = db.scalar(
        select(AuthToken).where(AuthToken.token_hash == hash_token(raw))
    )
    if token is None:
        raise AuthError("invalid token")
    if token.revoked_at is not None:
        raise AuthError("token has been revoked")
    if ensure_utc(token.expires_at) <= utcnow():
        raise AuthError("token has expired")
    return token


def authenticate(db: Session, raw: str) -> User:
    """Validate a bearer token and return its user (raises AuthError)."""
    token = _find_valid_token(db, raw)
    user = db.get(User, token.user_id)
    if user is None:
        raise AuthError("invalid token")
    return user


def logout(db: Session, raw: str) -> None:
    """Revoke the presented token immediately (raises AuthError if invalid)."""
    token = _find_valid_token(db, raw)
    token.revoked_at = utcnow()
    db.commit()


def get_profile(db: Session, user_id: int) -> UserProfile | None:
    """Fetch the profile belonging to the given user."""
    return db.scalar(select(UserProfile).where(UserProfile.user_id == user_id))


def update_profile(
    db: Session, profile: UserProfile, update: ProfileUpdate
) -> UserProfile:
    """Apply a partial profile update and persist it."""
    changes = update.model_dump(exclude_unset=True)
    for field, value in changes.items():
        setattr(profile, field, value)
    db.commit()
    return profile
