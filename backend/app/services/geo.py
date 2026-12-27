"""Distance, delivery time, and whether a restaurant is taking orders."""

from datetime import datetime
from math import asin, ceil, cos, radians, sin, sqrt
from zoneinfo import ZoneInfo

from app.config import get_settings
from app.models import Restaurant, User, utcnow
from app.services.errors import AppError

EARTH_RADIUS_KM = 6371
INDIA = ZoneInfo("Asia/Kolkata")


def distance_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Straight line over the ground (haversine)."""
    lat1, lng1, lat2, lng2 = map(radians, (lat1, lng1, lat2, lng2))
    a = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lng2 - lng1) / 2) ** 2
    return 2 * EARTH_RADIUS_KM * asin(sqrt(a))


def require_city(user: User) -> str:
    if user.city is None:
        raise AppError("CITY_MISSING", "Add your city to your profile first")
    return user.city


def eta_minutes(user: User, restaurant: Restaurant, prep_minutes: int) -> int | None:
    """Cooking plus travel. None when this restaurant does not deliver to the user's city."""
    if user.city != restaurant.city:
        return None
    km = distance_km(user.lat, user.lng, restaurant.lat, restaurant.lng)
    return ceil(prep_minutes + km / get_settings().delivery_speed_kmh * 60)


def in_open_hours(restaurant: Restaurant, moment: datetime) -> bool:
    """Do its opening hours cover this moment? closes_at itself is already closed."""
    clock = moment.astimezone(INDIA).time()
    opens, closes = restaurant.opens_at, restaurant.closes_at
    if opens < closes:
        return opens <= clock < closes
    return clock >= opens or clock < closes  # passes midnight, such as 18:00 to 02:00


def is_taking_orders(restaurant: Restaurant, now: datetime | None = None) -> bool:
    if not restaurant.is_open:
        return False
    return not get_settings().enforce_open_hours or in_open_hours(restaurant, now or utcnow())
