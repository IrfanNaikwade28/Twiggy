"""Authenticated profile endpoints."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_current_profile
from app.core.db import get_db
from app.models import UserProfile
from app.schemas.auth import ProfileResponse, ProfileUpdate
from app.services import auth as auth_service

router = APIRouter(prefix="/api", tags=["profile"])


@router.get(
    "/profile",
    response_model=ProfileResponse,
    summary="Get my profile",
)
def read_profile(profile: UserProfile = Depends(get_current_profile)) -> ProfileResponse:
    """Return the authenticated user's own profile.

    The user is resolved from the bearer token; there is no way to request
    another user's profile.
    """
    return ProfileResponse.model_validate(profile)


@router.patch(
    "/profile",
    response_model=ProfileResponse,
    summary="Update my profile",
)
def patch_profile(
    update: ProfileUpdate,
    profile: UserProfile = Depends(get_current_profile),
    db: Session = Depends(get_db),
) -> ProfileResponse:
    """Partially update the authenticated user's profile.

    Only provided fields change. ``lat``/``lng`` cannot be set here: delivery
    coordinates are never invented, they only come from real geocoding of an
    address (future work).
    """
    updated = auth_service.update_profile(db, profile, update)
    return ProfileResponse.model_validate(updated)
