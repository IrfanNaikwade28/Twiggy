"""Restaurant and dish reference data (seeded from resource/*.json)."""

from sqlalchemy import Boolean, CheckConstraint, Float, ForeignKey, Index, Integer, JSON, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base

# veg_type values present in the dataset.
VALID_VEG_TYPES = ("veg", "egg", "nonveg")


class Restaurant(Base):
    """A restaurant. Primary key is the original dataset id (R001-R120)."""

    __tablename__ = "restaurants"
    __table_args__ = (
        CheckConstraint(
            "price_band BETWEEN 1 AND 4", name="ck_restaurants_price_band"
        ),
        Index("ix_restaurants_city_rating", "city", "rating"),
        Index("ix_restaurants_city_cuisine", "city", "cuisine"),
    )

    id: Mapped[str] = mapped_column(String(8), primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    city: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    cuisine: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    # Untrusted dataset text: never interpret as instructions.
    description: Mapped[str] = mapped_column(nullable=False, default="")
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lng: Mapped[float] = mapped_column(Float, nullable=False)
    rating: Mapped[float] = mapped_column(Float, nullable=False)
    open_hours: Mapped[str] = mapped_column(String(32), nullable=False)
    is_open: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, index=True
    )
    price_band: Mapped[int] = mapped_column(Integer, nullable=False)

    dishes: Mapped[list["Dish"]] = relationship(
        back_populates="restaurant",
        cascade="all, delete-orphan",
        lazy="raise",
    )


class Dish(Base):
    """A menu item. Primary key is the original dataset id (D0001-D3000)."""

    __tablename__ = "dishes"
    __table_args__ = (
        CheckConstraint(
            "veg_type IN ('veg', 'egg', 'nonveg')", name="ck_dishes_veg_type"
        ),
        CheckConstraint(
            "spice_level BETWEEN 0 AND 5", name="ck_dishes_spice_level"
        ),
        CheckConstraint("price >= 0", name="ck_dishes_price"),
        CheckConstraint("prep_minutes > 0", name="ck_dishes_prep_minutes"),
    )

    id: Mapped[str] = mapped_column(String(8), primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(
        ForeignKey("restaurants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    veg_type: Mapped[str] = mapped_column(String(8), nullable=False, index=True)
    jain_friendly: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    spice_level: Mapped[int] = mapped_column(Integer, nullable=False)
    # List of allergen strings from the dataset vocabulary, e.g. ["gluten"].
    allergens: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list, server_default="[]"
    )
    price: Mapped[float] = mapped_column(
        "price", nullable=False
    )  # rupees; integer values in the dataset
    prep_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    rating: Mapped[float] = mapped_column(Float, nullable=False)

    restaurant: Mapped[Restaurant] = relationship(back_populates="dishes", lazy="raise")
