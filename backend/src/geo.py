import math

EARTH_RADIUS_KM = 6371.0088


def distance_km(a, b):
    """Great-circle (Haversine) distance between two items with lat/lng, rounded to 0.1 km."""
    lat1, lng1, lat2, lng2 = map(math.radians, (a["lat"], a["lng"], b["lat"], b["lng"]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    return round(2 * EARTH_RADIUS_KM * math.asin(math.sqrt(h)), 1)
