"""Driving directions for a delivery partner: route line, distance, time and turn-by-turn steps.

Uses any OSRM-compatible server (settings.ROUTING_BASE_URL; the public demo server by default, which is fine for testing but
should be replaced with your own or a paid provider in production). If the service is unreachable we fall back to a straight-line
estimate so the app never breaks.
"""
import hashlib
import json
import logging
import math
import urllib.request

from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)
MAX_POINTS = 500
CACHE_SECONDS = 45
TURN = {"left": "Turn left", "right": "Turn right", "slight left": "Bear left", "slight right": "Bear right",
        "sharp left": "Turn sharp left", "sharp right": "Turn sharp right", "straight": "Continue straight", "uturn": "Make a U-turn"}


def haversine_m(a, b):
    (la1, lo1), (la2, lo2) = a, b
    p1, p2 = math.radians(la1), math.radians(la2)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lo2 - lo1) / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(h))


def describe_step(step, leg_label):
    m, name = step.get("maneuver") or {}, (step.get("name") or "").strip()
    typ, mod = m.get("type", ""), m.get("modifier", "")
    onto = f" onto {name}" if name else ""
    if typ == "depart":
        return f"Head out{' on ' + name if name else ''}"
    if typ == "arrive":
        return f"Arrive at {leg_label}"
    if typ in ("roundabout", "rotary", "roundabout turn"):
        return f"At the roundabout, take exit {m['exit']}{onto}" if m.get("exit") else f"Go through the roundabout{onto}"
    if typ in ("on ramp", "off ramp", "ramp"):
        return f"Take the ramp{onto}"
    if typ == "merge":
        return f"Merge{onto}"
    if typ == "fork":
        return f"Keep {'left' if 'left' in mod else 'right' if 'right' in mod else 'straight'} at the fork{onto}"
    if typ == "end of road":
        return f"At the end of the road, {TURN.get(mod, 'turn').lower()}{onto}"
    return f"{TURN.get(mod, 'Continue')}{onto}"


def _thin(points):
    if len(points) <= MAX_POINTS:
        return points
    stride = math.ceil(len(points) / MAX_POINTS)
    out = points[::stride]
    if out[-1] != points[-1]:
        out.append(points[-1])
    return out


def _estimate(points):
    dist = sum(haversine_m(points[i], points[i + 1]) for i in range(len(points) - 1)) * 1.3  # roads are longer than the crow flies
    return {"provider": "estimate", "distance_m": round(dist), "duration_s": round(dist / (22 * 1000 / 3600)),
            "geometry": [list(p) for p in points], "steps": [], "legs": []}


def _osrm(points, labels):
    base = getattr(settings, "ROUTING_BASE_URL", "https://router.project-osrm.org").rstrip("/")
    coords = ";".join(f"{lng:.6f},{lat:.6f}" for lat, lng in points)
    req = urllib.request.Request(f"{base}/route/v1/driving/{coords}?overview=full&geometries=geojson&steps=true",
                                 headers={"User-Agent": "SmartCart/1.0 (delivery routing)"})
    with urllib.request.urlopen(req, timeout=6) as resp:  # noqa: S310 - fixed https endpoint from settings
        data = json.loads(resp.read().decode())
    if data.get("code") != "Ok" or not data.get("routes"):
        raise ValueError(f"routing service said {data.get('code')}")
    route = data["routes"][0]
    steps, legs = [], []
    for li, leg in enumerate(route.get("legs", [])):
        label = labels[li] if li < len(labels) else "your destination"
        legs.append({"label": label, "distance_m": round(leg.get("distance", 0)), "duration_s": round(leg.get("duration", 0))})
        for st in leg.get("steps", []):
            lng, lat = (st.get("maneuver") or {}).get("location", [None, None])
            steps.append({"instruction": describe_step(st, label), "distance_m": round(st.get("distance", 0)), "name": st.get("name", ""),
                          "type": (st.get("maneuver") or {}).get("type", ""), "modifier": (st.get("maneuver") or {}).get("modifier", ""),
                          "lat": lat, "lng": lng, "leg": li})
    geometry = _thin([[lat, lng] for lng, lat in route["geometry"]["coordinates"]])
    return {"provider": "osrm", "distance_m": round(route["distance"]), "duration_s": round(route["duration"]),
            "geometry": geometry, "steps": steps, "legs": legs}


def get_route(points, labels):
    """points: [(lat, lng), ...] (2 or 3). labels: name of each leg's end ("pickup", "the customer")."""
    key = "route:" + hashlib.sha1(json.dumps([[round(a, 4), round(b, 4)] for a, b in points]).encode()).hexdigest()
    hit = cache.get(key)
    if hit:
        return hit
    try:
        result = _osrm(points, labels)
        cache.set(key, result, CACHE_SECONDS)
        return result
    except Exception as exc:  # noqa: BLE001 - network, parse and service errors all fall back
        logger.warning("Routing service failed (%s); using a straight-line estimate", exc)
        return _estimate(points)
