"""Domain operations. Every stock movement is one DynamoDB transaction.

Bookkeeping (checked by tests after every case):
- hub stock is conserved: available_qty + quantity of its CLAIMED/IN_TRANSIT/DELIVERED claims
  equals seed + restocks.
- shelter reserved_qty = quantity of its CLAIMED/IN_TRANSIT/DELIVERED claims (committed blankets),
  delivered_qty = quantity of its DELIVERED claims,
  open_need = max(0, needed_qty - reserved_qty).
"""

import os
import uuid

import clock
import copilot
import db
import expiry
import routes
import seed_data
from web import ApiError

LEASE_SECONDS = int(os.environ.get("LEASE_SECONDS", "90"))
ACTIVE = ("CLAIMED", "IN_TRANSIT")
COMMITTED = ("CLAIMED", "IN_TRANSIT", "DELIVERED")
URGENCY_RANK = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2}
MAX_QTY = 500


# ---------- reads ----------

def _hub(hub_id):
    hub = db.get(db.HUBS, "hub_id", hub_id)
    if not hub:
        raise ApiError(404, "HUB_NOT_FOUND", f"No hub {hub_id}")
    return hub


def _shelter(shelter_id):
    shelter = db.get(db.SHELTERS, "shelter_id", shelter_id)
    if not shelter:
        raise ApiError(404, "SHELTER_NOT_FOUND", f"No shelter {shelter_id}")
    return shelter


def _claim(claim_id):
    claim = db.get(db.CLAIMS, "claim_id", claim_id)
    if not claim:
        raise ApiError(404, "CLAIM_NOT_FOUND", f"No claim {claim_id}")
    return claim


# ---------- transaction items ----------

def _claim_transition(claim_id, from_status, to_status, extra_cond="", remove_lease=False, **extra_vals):
    update = "SET #st = :to, updated_at = :t" + (" REMOVE expires_at" if remove_lease else "")
    return {
        "Update": {
            "TableName": db.CLAIMS,
            "Key": {"claim_id": db.ser(claim_id)},
            "UpdateExpression": update,
            "ConditionExpression": "#st = :from" + extra_cond,
            "ExpressionAttributeNames": {"#st": "status"},
            "ExpressionAttributeValues": db.vals(to=to_status, t=int(clock.now()), **{"from": from_status}, **extra_vals),
        }
    }


def _hub_restock_item(hub_id, qty):
    return {
        "Update": {
            "TableName": db.HUBS,
            "Key": {"hub_id": db.ser(hub_id)},
            "UpdateExpression": "SET available_qty = available_qty + :q",
            "ConditionExpression": "attribute_exists(hub_id)",
            "ExpressionAttributeValues": db.vals(q=qty),
        }
    }


def _shelter_reserve_item(shelter_id, qty):
    # open_need >= q implies open_need == needed - reserved (no clamp), so subtracting keeps the invariant.
    return {
        "Update": {
            "TableName": db.SHELTERS,
            "Key": {"shelter_id": db.ser(shelter_id)},
            "UpdateExpression": "SET reserved_qty = reserved_qty + :q, open_need = open_need - :q",
            "ConditionExpression": "open_need >= :q",
            "ExpressionAttributeValues": db.vals(q=qty),
        }
    }


def _shelter_release_item(shelter_id, qty):
    """Release a reservation. open_need needs max(0, ...), which an update expression cannot do,
    so read the shelter and write absolute values guarded by the values read (optimistic
    concurrency). Callers mark this item retryable so a lost race re-reads and retries."""
    s = _shelter(shelter_id)
    reserved = max(0, s["reserved_qty"] - qty)
    return {
        "Update": {
            "TableName": db.SHELTERS,
            "Key": {"shelter_id": db.ser(shelter_id)},
            "UpdateExpression": "SET reserved_qty = :nr, open_need = :no",
            "ConditionExpression": "reserved_qty = :r AND needed_qty = :n",
            "ExpressionAttributeValues": db.vals(
                nr=reserved, no=max(0, s["needed_qty"] - reserved), r=s["reserved_qty"], n=s["needed_qty"]
            ),
        }
    }


# ---------- alternatives ----------

TRIP_KEYS = ("distance_km", "eta_min", "distance_source")


def road_matrix():
    return routes.matrix(db.scan(db.HUBS), db.scan(db.SHELTERS))


def alternate_hubs(shelter, exclude_hub_id, qty):
    """Hubs with stock, nearest by road to the shelter (straight line if routing is unavailable)."""
    hubs = [h for h in db.scan(db.HUBS) if h["hub_id"] != exclude_hub_id and h["available_qty"] > 0]
    trips = road_matrix()
    for h in hubs:
        h.update(routes.trip(h, shelter, trips))
    hubs.sort(key=lambda h: (h["available_qty"] < qty, h["distance_km"], -h["available_qty"]))
    return [{k: h[k] for k in ("hub_id", "name", "available_qty", *TRIP_KEYS)} for h in hubs[:3]]


def alternate_shelters(origin, exclude_shelter_id, by_urgency=True):
    """Shelters still in need: most urgent, then biggest need, then nearest by road from `origin`."""
    shelters = [s for s in db.scan(db.SHELTERS) if s["shelter_id"] != exclude_shelter_id and s["open_need"] > 0]
    trips = road_matrix()
    for s in shelters:
        s.update(routes.trip(origin, s, trips))
    rank = (lambda s: URGENCY_RANK.get(s["urgency"], 9)) if by_urgency else (lambda s: 0)
    shelters.sort(key=lambda s: (rank(s), -s["open_need"], s["distance_km"]))
    keys = ("shelter_id", "name", "urgency", "open_need", *TRIP_KEYS)
    return [{k: s[k] for k in keys} for s in shelters[:3]]


# ---------- claims ----------

def create_claim(caller, body):
    caller.require_member()
    try:
        claim_id = str(uuid.UUID(str(body.get("request_id"))))
    except ValueError:
        raise ApiError(400, "BAD_REQUEST", "request_id must be a UUID") from None
    hub_id, shelter_id = body.get("hub_id"), body.get("shelter_id")
    if not isinstance(hub_id, str) or not isinstance(shelter_id, str):
        raise ApiError(400, "BAD_REQUEST", "hub_id and shelter_id are required")
    qty = body.get("quantity")
    if isinstance(qty, bool) or not isinstance(qty, int) or not 1 <= qty <= MAX_QTY:
        raise ApiError(400, "BAD_REQUEST", f"quantity must be an integer between 1 and {MAX_QTY}")

    existing = db.get(db.CLAIMS, "claim_id", claim_id)
    if existing:
        return _replay(existing, caller)
    hub, shelter = _hub(hub_id), _shelter(shelter_id)

    created = int(clock.now())
    claim = {
        "claim_id": claim_id,
        "hub_id": hub_id,
        "shelter_id": shelter_id,
        "volunteer_name": caller.name,
        "volunteer_sub": caller.sub,
        "quantity": qty,
        "status": "CLAIMED",
        "created_at": created,
        "updated_at": created,
        "expires_at": created + LEASE_SECONDS,
        "schedule_name": f"claim-{claim_id}",
    }
    items = [
        {
            "Update": {
                "TableName": db.HUBS,
                "Key": {"hub_id": db.ser(hub_id)},
                "UpdateExpression": "SET available_qty = available_qty - :q",
                "ConditionExpression": "available_qty >= :q",
                "ExpressionAttributeValues": db.vals(q=qty),
            }
        },
        _shelter_reserve_item(shelter_id, qty),
        {
            "Put": {
                "TableName": db.CLAIMS,
                "Item": db.item(claim),
                "ConditionExpression": "attribute_not_exists(claim_id)",
            }
        },
    ]
    try:
        try:
            retries = db.transact(lambda: (items, ()), op="claim")
        except db.TxCancelled as first:
            # Stock may be held by leases that ran out before Scheduler fired: release, try once more.
            if first.failed(2) or not expire_overdue():
                raise
            try:
                retries = first.retries + db.transact(lambda: (items, ()), op="claim")
            except db.TxCancelled as second:
                second.retries += first.retries
                raise
    except db.TxCancelled as exc:
        retries = exc.retries
        if exc.failed(2):
            return _replay(_claim(claim_id), caller)
        # When both conditions fail DynamoDB may report only one; prefer the hub if it is really short.
        if exc.failed(0) or _hub(hub_id)["available_qty"] < qty:
            raise ApiError(
                409, "HUB_STOCK_EXHAUSTED", f"{hub_id} does not have {qty} blankets left",
                alternate_hubs=alternate_hubs(shelter, hub_id, qty), retries=retries,
            ) from None
        if exc.failed(1):
            raise ApiError(
                409, "SHELTER_NEED_FILLED", f"{shelter_id} no longer needs {qty} blankets",
                alternate_shelters=alternate_shelters(hub, shelter_id), retries=retries,
            ) from None
        raise
    except db.ConflictExhausted:
        raise ApiError(503, "BUSY", "Too much contention, retry with the same request_id") from None

    claim["scheduled"] = expiry.schedule(claim_id, claim["schedule_name"], claim["expires_at"])
    return 200, {"claim": claim, "replayed": False, "retries": retries}


def _replay(claim, caller):
    if claim["volunteer_sub"] != caller.sub:
        raise ApiError(409, "REQUEST_ID_CONFLICT", "request_id already used by another account")
    return 200, {"claim": claim, "replayed": True, "retries": 0}


def _release(claim, to_status, extra_cond="", **extra_vals):
    """CLAIMED/IN_TRANSIT -> CANCELLED/EXPIRED: restock hub, release shelter reservation."""
    def build():
        return [
            _claim_transition(claim["claim_id"], claim["status"], to_status, extra_cond, remove_lease=True, **extra_vals),
            _hub_restock_item(claim["hub_id"], claim["quantity"]),
            _shelter_release_item(claim["shelter_id"], claim["quantity"]),
        ], {2}

    db.transact(build, op=f"release_{to_status.lower()}")
    expiry.cancel(claim.get("schedule_name"))


def expire_claim(claim_id):
    """Expire one overdue lease. Returns True if this call expired it, False if it had moved on."""
    claim = db.get(db.CLAIMS, "claim_id", claim_id)
    now = int(clock.now())
    if not claim or claim["status"] != "CLAIMED" or claim.get("expires_at", now + 1) > now:
        return False
    try:
        _release(claim, "EXPIRED", " AND expires_at <= :now", now=now)
    except db.TxCancelled as exc:
        if exc.failed(0):
            return False
        raise
    return True


TRANSITIONS = {"IN_TRANSIT": ("CLAIMED",), "DELIVERED": ("IN_TRANSIT",), "CANCELLED": ACTIVE}


def set_status(caller, claim_id, body):
    target = body.get("status")
    if target not in TRANSITIONS:
        raise ApiError(400, "BAD_REQUEST", f"status must be one of {', '.join(TRANSITIONS)}")
    claim = _claim(claim_id)
    if claim["volunteer_sub"] != caller.sub and not caller.is_coordinator:
        raise ApiError(403, "FORBIDDEN", "Only the claiming volunteer or a coordinator can update this claim")
    if claim["status"] == "CLAIMED" and claim["expires_at"] <= clock.now():
        expire_claim(claim_id)
        claim = _claim(claim_id)
    if claim["status"] not in TRANSITIONS[target]:
        code = "LEASE_EXPIRED" if claim["status"] == "EXPIRED" else "INVALID_TRANSITION"
        raise ApiError(409, code, f"Claim is {claim['status']}, cannot move to {target}", claim=claim)

    try:
        if target == "IN_TRANSIT":
            db.transact(lambda: ([_claim_transition(
                claim_id, "CLAIMED", "IN_TRANSIT", " AND expires_at > :now", remove_lease=True, now=int(clock.now())
            )], ()), op="start")
            expiry.cancel(claim.get("schedule_name"))
        elif target == "DELIVERED":
            db.transact(lambda: ([
                _claim_transition(claim_id, "IN_TRANSIT", "DELIVERED"),
                {
                    "Update": {
                        "TableName": db.SHELTERS,
                        "Key": {"shelter_id": db.ser(claim["shelter_id"])},
                        "UpdateExpression": "SET delivered_qty = delivered_qty + :q",
                        "ConditionExpression": "attribute_exists(shelter_id)",
                        "ExpressionAttributeValues": db.vals(q=claim["quantity"]),
                    }
                },
            ], ()), op="deliver")
        else:
            _release(claim, "CANCELLED")
    except db.TxCancelled as exc:
        if exc.failed(0):
            raise ApiError(409, "CLAIM_STATE_CHANGED", "Claim changed while updating, refresh and retry",
                           claim=_claim(claim_id)) from None
        raise
    except db.ConflictExhausted:
        raise ApiError(503, "BUSY", "Too much contention, retry") from None
    return 200, {"claim": _claim(claim_id)}


def reroute(caller, claim_id, body):
    caller.require_coordinator()
    new_id = body.get("new_shelter_id")
    if not isinstance(new_id, str):
        raise ApiError(400, "BAD_REQUEST", "new_shelter_id is required")
    claim = _claim(claim_id)
    if claim["status"] not in ACTIVE:
        raise ApiError(409, "CLAIM_STATE_CHANGED", f"Claim is {claim['status']}", claim=claim)
    if new_id == claim["shelter_id"]:
        raise ApiError(400, "BAD_REQUEST", "Claim already goes to that shelter")
    _shelter(new_id)
    qty, old_id = claim["quantity"], claim["shelter_id"]

    def build():
        move = _claim_transition(claim_id, claim["status"], claim["status"], " AND shelter_id = :old", old=old_id, new=new_id)
        move["Update"]["UpdateExpression"] += ", shelter_id = :new"
        return [move, _shelter_reserve_item(new_id, qty), _shelter_release_item(old_id, qty)], {2}

    try:
        db.transact(build, op="reroute")
    except db.TxCancelled as exc:
        if exc.failed(0):
            raise ApiError(409, "CLAIM_STATE_CHANGED", "Claim changed while rerouting", claim=_claim(claim_id)) from None
        if exc.failed(1):
            raise ApiError(409, "TARGET_NEED_FILLED", f"{new_id} no longer needs {qty} blankets",
                           alternate_shelters=alternate_shelters(_shelter(old_id), old_id, by_urgency=False)) from None
        raise
    except db.ConflictExhausted:
        raise ApiError(409, "REROUTE_CONFLICT", "Shelters kept changing, retry the reroute") from None
    return 200, {"claim": _claim(claim_id)}


# ---------- coordinator ----------

def restock(caller, hub_id, body):
    caller.require_coordinator()
    qty = body.get("quantity")
    if isinstance(qty, bool) or not isinstance(qty, int) or not 1 <= qty <= 1000:
        raise ApiError(400, "BAD_REQUEST", "quantity must be an integer between 1 and 1000")
    try:
        db.transact(lambda: ([_hub_restock_item(hub_id, qty)], ()), op="restock")
    except db.TxCancelled:
        raise ApiError(404, "HUB_NOT_FOUND", f"No hub {hub_id}") from None
    return 200, {"hub": _hub(hub_id)}


def update_shelter(caller, shelter_id, body):
    caller.require_coordinator()
    needed = body.get("needed_qty")
    if isinstance(needed, bool) or not isinstance(needed, int) or not 0 <= needed <= 10000:
        raise ApiError(400, "BAD_REQUEST", "needed_qty must be an integer between 0 and 10000")

    def build():
        s = _shelter(shelter_id)
        return [{
            "Update": {
                "TableName": db.SHELTERS,
                "Key": {"shelter_id": db.ser(shelter_id)},
                "UpdateExpression": "SET needed_qty = :n, open_need = :o",
                "ConditionExpression": "reserved_qty = :r",
                "ExpressionAttributeValues": db.vals(n=needed, o=max(0, needed - s["reserved_qty"]), r=s["reserved_qty"]),
            }
        }], {0}

    try:
        db.transact(build, op="update_shelter")
    except db.ConflictExhausted:
        raise ApiError(503, "BUSY", "Shelter kept changing, retry") from None
    shelter = _shelter(shelter_id)
    result = {"shelter": shelter, "reroute_required": shelter["reserved_qty"] > needed}
    if result["reroute_required"]:
        affected = [c for status in ACTIVE for c in db.query_shelter_claims(shelter_id, status)]
        affected.sort(key=lambda c: c["created_at"], reverse=True)
        result |= {
            "shortfall": shelter["reserved_qty"] - needed,
            "affected_claims": affected,
            "recommended_shelters": alternate_shelters(shelter, shelter_id, by_urgency=False),
        }
    return 200, result


def seed(caller):
    caller.require_coordinator()
    db.replace_all(db.CLAIMS, "claim_id", [])
    db.replace_all(db.HUBS, "hub_id", seed_data.HUBS)
    db.replace_all(db.SHELTERS, "shelter_id", seed_data.SHELTERS)
    return 200, board()[1]


# ---------- board ----------

def expire_overdue(claims=None):
    """Lazy fallback for EventBridge Scheduler: expire every CLAIMED lease that has run out."""
    now = clock.now()
    claims = db.scan(db.CLAIMS) if claims is None else claims
    return sum(expire_claim(c["claim_id"]) for c in claims if c["status"] == "CLAIMED" and c["expires_at"] <= now)


def board(caller=None):
    claims = db.scan(db.CLAIMS)
    if expire_overdue(claims):
        claims = db.scan(db.CLAIMS)
    claims.sort(key=lambda c: c["created_at"], reverse=True)
    hubs = sorted(db.scan(db.HUBS), key=lambda h: h["hub_id"])
    shelters = sorted(db.scan(db.SHELTERS), key=lambda s: s["shelter_id"])
    return 200, {
        "hubs": hubs,
        "shelters": shelters,
        "routes": routes.matrix(hubs, shelters),
        "copilot": copilot.ENABLED,
        "claims": claims[:100],
        "lease_seconds": LEASE_SECONDS,
        "server_epoch": round(clock.now(), 3),
    }


# ---------- dispatch copilot ----------

def copilot_suggest(caller):
    """Coordinator-only. Off (404) unless the stack's CopilotEnabled flag is on."""
    if not copilot.ENABLED:
        raise ApiError(404, "NOT_FOUND", "Copilot is not enabled")
    caller.require_coordinator()
    claims = db.scan(db.CLAIMS)
    if expire_overdue(claims):
        claims = db.scan(db.CLAIMS)
    return 200, copilot.suggest(db.scan(db.HUBS), db.scan(db.SHELTERS), claims)
