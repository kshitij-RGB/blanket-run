"""HTTP plumbing: API errors, JSON responses, request bodies, caller identity from the JWT."""

import base64
import json
from dataclasses import dataclass

COORDINATORS = "coordinators"
VOLUNTEERS = "volunteers"


class ApiError(Exception):
    def __init__(self, status, code, message, **extra):
        super().__init__(message)
        self.status, self.code, self.message, self.extra = status, code, message, extra

    def body(self):
        return {"error": self.code, "message": self.message, **self.extra}


def respond(status, body):
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json", "Cache-Control": "no-store"},
        "body": json.dumps(body),
    }


def json_body(event):
    raw = event.get("body")
    if not raw:
        return {}
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode()
    try:
        body = json.loads(raw)
    except ValueError:
        raise ApiError(400, "BAD_JSON", "Request body is not valid JSON") from None
    if not isinstance(body, dict):
        raise ApiError(400, "BAD_JSON", "Request body must be a JSON object")
    return body


def int_field(body, name, lo, hi):
    value = body.get(name)
    if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
        raise ApiError(400, "BAD_REQUEST", f"{name} must be an integer between {lo} and {hi}")
    return value


def str_field(body, name):
    value = body.get(name)
    if not isinstance(value, str) or not value.strip() or len(value) > 64:
        raise ApiError(400, "BAD_REQUEST", f"{name} is required")
    return value.strip()


@dataclass(frozen=True)
class Caller:
    sub: str
    name: str
    groups: frozenset

    @property
    def is_coordinator(self):
        return COORDINATORS in self.groups

    def require_coordinator(self):
        if not self.is_coordinator:
            raise ApiError(403, "FORBIDDEN", "Coordinators only")

    def require_member(self):
        if not self.groups & {COORDINATORS, VOLUNTEERS}:
            raise ApiError(403, "FORBIDDEN", "Account is not in the volunteers or coordinators group")


def _groups(raw):
    # HTTP API JWT authorizers pass array claims as a string like "[coordinators volunteers]".
    if isinstance(raw, list):
        return frozenset(raw)
    if isinstance(raw, str):
        return frozenset(g for g in raw.strip("[]").replace(",", " ").split() if g)
    return frozenset()


def caller(event):
    claims = event.get("requestContext", {}).get("authorizer", {}).get("jwt", {}).get("claims")
    if not claims or "sub" not in claims:
        raise ApiError(401, "UNAUTHENTICATED", "Sign in required")
    name = claims.get("name") or claims.get("cognito:username") or claims.get("username") or claims["sub"]
    return Caller(sub=claims["sub"], name=name, groups=_groups(claims.get("cognito:groups")))
