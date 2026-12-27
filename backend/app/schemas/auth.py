"""Request/response schemas for authentication and profile endpoints."""

from typing import Literal

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

from app.core.allergens import normalize_allergens

# Supported dietary preferences (challenge contract).
Diet = Literal["veg", "jain", "eggetarian", "nonveg"]


def _clean_city(value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("city must not be empty")
    if len(cleaned) > 64:
        raise ValueError("city must be at most 64 characters")
    return cleaned


def _clean_address(value: str | None) -> str | None:
    """Trim an address; an empty address means "no address" (None)."""
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


class EvalTokenRequest(BaseModel):
    """POST /api/eval/token payload."""

    diet: Diet
    allergens: list[str] = Field(default_factory=list)
    city: str = Field(min_length=1, max_length=64)
    budget: float = Field(gt=0, allow_inf_nan=False)

    @field_validator("allergens")
    @classmethod
    def _normalize_allergens(cls, value: list[str]) -> list[str]:
        return normalize_allergens(value)

    @field_validator("city")
    @classmethod
    def _validate_city(cls, value: str) -> str:
        return _clean_city(value)


class SignupRequest(BaseModel):
    """POST /api/auth/signup payload.

    diet and city are required because every profile stores them
    (the database forbids NULL); no values are invented on the user's behalf.
    """

    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    diet: Diet
    city: str = Field(min_length=1, max_length=64)
    allergens: list[str] = Field(default_factory=list)
    budget: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    address: str | None = Field(default=None, max_length=500)

    @field_validator("allergens")
    @classmethod
    def _normalize_allergens(cls, value: list[str]) -> list[str]:
        return normalize_allergens(value)

    @field_validator("city")
    @classmethod
    def _validate_city(cls, value: str) -> str:
        return _clean_city(value)

    @field_validator("address")
    @classmethod
    def _validate_address(cls, value: str | None) -> str | None:
        return _clean_address(value)


class LoginRequest(BaseModel):
    """POST /api/auth/login payload."""

    email: EmailStr
    # Any non-empty password; correctness is verified against the hash.
    password: str = Field(min_length=1, max_length=128)


class TokenResponse(BaseModel):
    """The raw token, returned exactly once."""

    token: str = Field(min_length=1, description="Bearer token for Authorization headers")


class MessageResponse(BaseModel):
    """Generic status message."""

    message: str


class ProfileResponse(BaseModel):
    """GET /api/profile payload.

    ``lat``/``lng`` are read-only: they stay null until real geocoding of the
    delivery address exists. Coordinates are never invented.
    """

    diet: Diet
    allergens: list[str]
    city: str
    address: str | None
    lat: float | None
    lng: float | None
    budget: float | None

    model_config = {"from_attributes": True}


class ProfileUpdate(BaseModel):
    """PATCH /api/profile payload: every field optional (absent = unchanged).

    Explicit null clears ``budget``/``address``; ``diet``/``city``/``allergens``
    may not be null because the profile requires them.
    """

    diet: Diet | None = None
    allergens: list[str] | None = None
    city: str | None = None
    budget: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    address: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _reject_null_required_fields(self) -> "ProfileUpdate":
        for name in ("diet", "city", "allergens"):
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(f"{name} cannot be null")
        return self

    @field_validator("allergens")
    @classmethod
    def _normalize_allergens(cls, value: list[str] | None) -> list[str] | None:
        return None if value is None else normalize_allergens(value)

    @field_validator("city")
    @classmethod
    def _validate_city(cls, value: str | None) -> str | None:
        return None if value is None else _clean_city(value)

    @field_validator("address")
    @classmethod
    def _validate_address(cls, value: str | None) -> str | None:
        return _clean_address(value)
