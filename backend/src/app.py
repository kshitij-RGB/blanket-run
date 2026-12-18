"""ApiFunction: single Lambda router behind the HTTP API (payload format 2.0, Cognito JWT authorizer)."""

import tracing  # noqa: F401  (first: patches botocore for X-Ray before any client exists)

import json
import time
import traceback

import metrics
import relief
from web import ApiError, caller, json_body, respond

ROUTES = {
    "GET /board": lambda who, p, b: relief.board(who),
    "POST /claims": lambda who, p, b: relief.create_claim(who, b),
    "PATCH /claims/{claim_id}/status": lambda who, p, b: relief.set_status(who, p["claim_id"], b),
    "POST /claims/{claim_id}/reroute": lambda who, p, b: relief.reroute(who, p["claim_id"], b),
    "POST /hubs/{hub_id}/restock": lambda who, p, b: relief.restock(who, p["hub_id"], b),
    "PATCH /shelters/{shelter_id}": lambda who, p, b: relief.update_shelter(who, p["shelter_id"], b),
    "POST /admin/seed": lambda who, p, b: relief.seed(who),
    "POST /copilot/suggest": lambda who, p, b: relief.copilot_suggest(who),
}


def dispatch(route, event):
    try:
        if route not in ROUTES:
            raise ApiError(404, "NOT_FOUND", f"No route {route}")
        who = caller(event)
        return ROUTES[route](who, event.get("pathParameters") or {}, json_body(event))
    except ApiError as exc:
        if exc.status >= 500 or exc.status == 409:
            print(json.dumps({"msg": "api error", "route": route, "status": exc.status, "code": exc.code}))
        return exc.status, exc.body()
    except Exception:
        print(json.dumps({"msg": "unhandled", "route": route, "trace": traceback.format_exc()}))
        return 500, {"error": "INTERNAL", "message": "Internal error"}


def handler(event, context):
    started = time.perf_counter()
    cold = metrics.cold_start("api")
    route = event.get("routeKey")
    status, body = dispatch(route, event)
    if route == "POST /claims":
        body["cold_start"] = cold
        metrics.claim(status, (time.perf_counter() - started) * 1000, body.get("retries", 0), cold)
    return respond(status, body)
