"""Delivery ETA estimation.

    ETA = preparation time + estimated travel time

Travel time comes from the Haversine great-circle distance between the
restaurant coordinates and the user's delivery coordinates, divided by a
configurable average delivery speed. Preparation time comes from the actual
dishes involved.

Coordinates are never invented: if the user has no delivery coordinates,
the ETA is honestly reported as unavailable.
"""

import math
from dataclasses import dataclass

from app.core.config import settings

EARTH_RADIUS_KM = 6371.0


@dataclass(frozen=True)
class EtaResult:
    """ETA breakdown distinguishing travel from preparation."""

    available: bool
    eta_minutes: int | None  # ceil(prep + travel); None when unavailable
    prep_minutes: int | None
    travel_minutes: float | None
    distance_km: float | None
    reason: str | None = None  # why unavailable, when available is False

    def to_dict(self) -> dict:
        return {
            "available": self.available,
            "eta_minutes": self.eta_minutes,
            "prep_minutes": self.prep_minutes,
            "travel_minutes": self.travel_minutes,
            "distance_km": self.distance_km,
            "reason": self.reason,
        }


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance between two points in kilometres."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)
    a = (
        math.sin(d_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    )
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def estimate_eta(
    *,
    restaurant_lat: float,
    restaurant_lng: float,
    delivery_lat: float | None,
    delivery_lng: float | None,
    prep_minutes: int,
    speed_kmh: float | None = None,
) -> EtaResult:
    """Estimate delivery ETA. Returns an unavailable result (with a reason)
    when delivery coordinates are missing — never a fabricated number."""
    prep = max(int(prep_minutes), 0)

    if delivery_lat is None or delivery_lng is None:
        return EtaResult(
            available=False,
            eta_minutes=None,
            prep_minutes=prep,
            travel_minutes=None,
            distance_km=None,
            reason="delivery coordinates unavailable; ETA cannot be estimated",
        )

    speed = speed_kmh if speed_kmh is not None else settings.delivery_speed_kmh
    distance = haversine_km(restaurant_lat, restaurant_lng, delivery_lat, delivery_lng)
    travel = distance / speed * 60.0
    return EtaResult(
        available=True,
        eta_minutes=math.ceil(prep + travel),
        prep_minutes=prep,
        travel_minutes=round(travel, 1),
        distance_km=round(distance, 2),
        reason=None,
    )
