"""Road distance and ETA from Amazon Location Service (Routes API), with a Haversine fallback.

One CalculateRouteMatrix call covers every trip the app recommends: origins are all hubs and shelters,
destinations are all shelters (hub -> shelter for runs and 409 alternatives, shelter -> shelter for
reroutes). The matrix is cached per Lambda instance for 15 minutes, so polls and pushes don't call
Location; if the call fails, trips fall back to straight-line distance and say so ("straight").
"""

import json
import os
import time
from functools import cache

import boto3
from botocore.config import Config

import geo

ENABLED = os.environ.get("ROUTES_ENABLED", "false").lower() == "true"
TTL_SECONDS = 15 * 60
RETRY_AFTER_FAILURE_SECONDS = 60

_cache = {"key": None, "at": 0.0, "routes": {}}


@cache
def client():
    # Short timeouts: a slow routing call must never hold up a claim; we fall back instead.
    return boto3.client("geo-routes", config=Config(connect_timeout=1, read_timeout=2, retries={"max_attempts": 1}))


def _id(node):
    return node.get("hub_id") or node.get("shelter_id")


def _fetch(origins, destinations):
    resp = client().calculate_route_matrix(
        Origins=[{"Position": [float(o["lng"]), float(o["lat"])]} for o in origins],
        Destinations=[{"Position": [float(d["lng"]), float(d["lat"])]} for d in destinations],
        RoutingBoundary={"Unbounded": True},
        TravelMode="Car",
        DepartNow=True,
    )
    routes = {}
    for o, row in zip(origins, resp["RouteMatrix"]):
        for d, cell in zip(destinations, row):
            if _id(o) != _id(d) and not cell.get("Error") and cell.get("Distance") is not None:
                routes[f"{_id(o)}>{_id(d)}"] = {
                    "km": round(cell["Distance"] / 1000, 1),
                    "min": max(1, round(cell["Duration"] / 60)),
                }
    return routes


def matrix(hubs, shelters):
    """{"H-1>S-2": {"km": 6.2, "min": 14}, ...} road trips, or {} when routing is off or failing."""
    if not ENABLED or not shelters:
        return {}
    origins = sorted(hubs, key=_id) + sorted(shelters, key=_id)
    key = json.dumps([[_id(n), float(n["lat"]), float(n["lng"])] for n in origins])
    age = time.time() - _cache["at"]
    fresh = TTL_SECONDS if _cache["routes"] else RETRY_AFTER_FAILURE_SECONDS
    if _cache["key"] == key and age < fresh:
        return _cache["routes"]
    try:
        routes = _fetch(origins, sorted(shelters, key=_id))
    except Exception as exc:  # any failure (throttle, timeout, permissions) -> straight-line fallback
        print(json.dumps({"msg": "route matrix failed, using straight-line distance", "error": str(exc)[:200]}))
        routes = {}
    _cache.update(key=key, at=time.time(), routes=routes)
    return routes


def trip(origin, destination, routes):
    """Distance/ETA for one trip: road if we have it, else straight line (no ETA)."""
    road = routes.get(f"{_id(origin)}>{_id(destination)}")
    if road:
        return {"distance_km": road["km"], "eta_min": road["min"], "distance_source": "road"}
    return {"distance_km": geo.distance_km(origin, destination), "eta_min": None, "distance_source": "straight"}


def reset_cache():
    _cache.update(key=None, at=0.0, routes={})
