"""Small geo helpers: no external services, no API keys."""
from datetime import timedelta
from math import asin, cos, radians, sin, sqrt

from django.utils import timezone

EARTH_KM = 6371.0088
# Straight-line distance understates road distance in Indian cities; 1.3 is a sensible default.
ROAD_FACTOR = 1.3
DEFAULT_SPEED_KMH = 22.0
MIN_SPEED_KMH, MAX_SPEED_KMH = 12.0, 45.0


def haversine_km(lat1, lng1, lat2, lng2):
    lat1, lng1, lat2, lng2 = (float(x) for x in (lat1, lng1, lat2, lng2))
    d_lat, d_lng = radians(lat2 - lat1), radians(lng2 - lng1)
    a = sin(d_lat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(d_lng / 2) ** 2
    return 2 * EARTH_KM * asin(sqrt(a))


def clamp_speed(kmh):
    if kmh is None:
        return DEFAULT_SPEED_KMH
    return max(MIN_SPEED_KMH, min(MAX_SPEED_KMH, kmh))


def estimate_eta(lat, lng, dest_lat, dest_lng, speed_kmh=None, now=None):
    """Arrival time from the current position to the destination, or None without coordinates."""
    if None in (lat, lng, dest_lat, dest_lng):
        return None
    km = haversine_km(lat, lng, dest_lat, dest_lng) * ROAD_FACTOR
    minutes = km / clamp_speed(speed_kmh) * 60
    return (now or timezone.now()) + timedelta(minutes=minutes)
