"""Turn an address or PIN code into map coordinates, for orders and pickup points that have no pinned location.

Uses OpenStreetMap's Nominatim (free, no key). Its usage policy allows light use only (about one request per second,
a real User-Agent, and caching), which is why every answer is cached and a shipment is looked up once. For heavy traffic
point GEOCODER_BASE_URL at your own Nominatim instance.
"""
import json
import logging
import urllib.parse
import urllib.request

from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)
CACHE_SECONDS = 60 * 60 * 24 * 30


def _lookup(params):
    if not getattr(settings, "GEOCODER_ENABLED", True):
        return None
    base = getattr(settings, "GEOCODER_BASE_URL", "https://nominatim.openstreetmap.org").rstrip("/")
    key = "geo:" + json.dumps(params, sort_keys=True)
    hit = cache.get(key)
    if hit is not None:
        return hit or None
    query = urllib.parse.urlencode({"format": "jsonv2", "limit": 1, "countrycodes": "in", **params})
    req = urllib.request.Request(f"{base}/search?{query}", headers={"User-Agent": getattr(settings, "GEOCODER_USER_AGENT", "SmartCart/1.0 (order delivery)")})
    try:
        with urllib.request.urlopen(req, timeout=4) as resp:  # noqa: S310 - fixed endpoint from settings
            rows = json.loads(resp.read().decode())
    except Exception as exc:  # noqa: BLE001 - network or parse problems just mean "unknown"
        logger.warning("Geocoder failed (%s)", exc)
        return None
    result = (round(float(rows[0]["lat"]), 6), round(float(rows[0]["lon"]), 6)) if rows else ()
    cache.set(key, result, CACHE_SECONDS)
    return result or None


def geocode_address(address, pincode=""):
    """Best-effort (lat, lng) or None. Tries the full address first, then just the PIN code."""
    address = (address or "").strip()
    if address:
        found = _lookup({"q": address})
        if found:
            return found
    pincode = str(pincode or "").strip()
    if pincode.isdigit() and len(pincode) == 6:
        return _lookup({"postalcode": pincode, "country": "India"})
    return None
