import uuid

import boto3
import pytest
from botocore.exceptions import ClientError
from conftest import COORD, NOBODY, VOL, VOL2

import db
import expire_handler


def schedule_exists(name):
    try:
        boto3.client("scheduler").get_schedule(Name=name, GroupName="blanket-run-test")
        return True
    except ClientError:
        return False


# ---------- auth ----------

def test_unauthenticated_is_401(api):
    assert api.call("GET /board", who=None)[0] == 401


@pytest.mark.parametrize("route,path,body", [
    ("POST /admin/seed", {}, None),
    ("POST /hubs/{hub_id}/restock", {"hub_id": "H-1"}, {"quantity": 5}),
    ("PATCH /shelters/{shelter_id}", {"shelter_id": "S-1"}, {"needed_qty": 5}),
    ("POST /claims/{claim_id}/reroute", {"claim_id": str(uuid.uuid4())}, {"new_shelter_id": "S-1"}),
])
def test_coordinator_routes_reject_volunteers(api, route, path, body):
    status, data = api.call(route, VOL, body, **path)
    assert (status, data["error"]) == (403, "FORBIDDEN")


def test_account_without_group_cannot_claim(api):
    assert api.claim(who=NOBODY)[0] == 403


def test_groups_claim_as_list_is_accepted(api):
    assert api.claim(who={**VOL, "cognito:groups": ["volunteers"]})[0] == 200


# ---------- seed / board ----------

def test_seed_board(api, clk):
    board = api.board()
    assert [(h["hub_id"], h["available_qty"]) for h in board["hubs"]] == [("H-1", 20), ("H-2", 15), ("H-3", 25)]
    assert [(s["shelter_id"], s["urgency"], s["needed_qty"], s["open_need"]) for s in board["shelters"]] == [
        ("S-1", "CRITICAL", 10, 10), ("S-2", "HIGH", 25, 25), ("S-3", "MEDIUM", 15, 15)]
    assert board["claims"] == [] and board["server_epoch"] == clk.t and board["lease_seconds"] == 90


def test_seed_resets_claims_and_stock(api):
    api.claim()
    api.call("POST /hubs/{hub_id}/restock", COORD, {"quantity": 7}, hub_id="H-2")
    api.call("POST /admin/seed", COORD)
    board = api.board()
    assert board["claims"] == [] and board["hubs"][0]["available_qty"] == 20 and board["hubs"][1]["available_qty"] == 15


# ---------- claims ----------

def test_claim_reserves_atomically_and_schedules_expiry(api, clk):
    status, data = api.claim()
    claim = data["claim"]
    assert status == 200 and claim["status"] == "CLAIMED" and data["replayed"] is False
    assert claim["volunteer_name"] == "Ravi" and claim["volunteer_sub"] == "sub-ravi"
    assert claim["expires_at"] == int(clk.t) + 90
    assert claim["scheduled"] is True and schedule_exists(claim["schedule_name"])
    assert api.hub("H-1")["available_qty"] == 10
    s2 = api.shelter("S-2")
    assert (s2["reserved_qty"], s2["open_need"]) == (10, 15)


def test_volunteer_name_comes_from_token_not_body(api):
    body = {"request_id": str(uuid.uuid4()), "hub_id": "H-1", "shelter_id": "S-2", "quantity": 1,
            "volunteer_name": "Someone Else"}
    assert api.call("POST /claims", VOL, body)[1]["claim"]["volunteer_name"] == "Ravi"


def test_duplicate_request_id_is_idempotent(api):
    rid = str(uuid.uuid4())
    first = api.claim(request_id=rid)[1]["claim"]
    status, data = api.claim(request_id=rid)
    assert status == 200 and data["replayed"] is True and data["claim"] == {
        k: v for k, v in first.items() if k != "scheduled"}
    assert api.hub("H-1")["available_qty"] == 10


def test_request_id_reuse_by_another_account_is_rejected(api):
    rid = str(uuid.uuid4())
    api.claim(request_id=rid)
    assert api.claim(request_id=rid, who=VOL2)[1]["error"] == "REQUEST_ID_CONFLICT"


def test_five_claims_two_win_three_get_hub_exhausted(api):
    results = [api.claim(quantity=10, who=VOL if i % 2 else VOL2) for i in range(5)]
    assert sorted(s for s, _ in results) == [200, 200, 409, 409, 409]
    losers = [d for s, d in results if s == 409]
    assert {d["error"] for d in losers} == {"HUB_STOCK_EXHAUSTED"}
    # Nearest hub with enough stock to S-2 (Secunderabad) first.
    assert [h["hub_id"] for h in losers[0]["alternate_hubs"]] == ["H-2", "H-3"]
    assert api.hub("H-1")["available_qty"] == 0
    s2 = api.shelter("S-2")
    assert (s2["reserved_qty"], s2["open_need"]) == (20, 5)


def test_rejected_claim_reports_conflict_retries(api, monkeypatch):
    """A claim that loses after a TransactionConflict retry says so in its 409."""
    api.claim(quantity=10)
    api.claim(quantity=10)
    real = db.client().transact_write_items
    calls = {"n": 0}

    def conflict_then_real(**kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise ClientError({"Error": {"Code": "TransactionCanceledException", "Message": "conflict"},
                               "CancellationReasons": [{"Code": "TransactionConflict"}, {"Code": "None"}, {"Code": "None"}]},
                              "TransactWriteItems")
        return real(**kwargs)

    monkeypatch.setattr(db.client(), "transact_write_items", conflict_then_real)
    status, data = api.claim(quantity=10)
    assert (status, data["error"], data["retries"]) == (409, "HUB_STOCK_EXHAUSTED", 1)
    assert data["cold_start"] in (True, False)


def test_hub_reason_preferred_when_dynamodb_reports_only_shelter(api, monkeypatch):
    """Real DynamoDB may flag just one of two failing conditions; the hub reason must still win."""
    api.claim(quantity=10)
    api.claim(quantity=10)  # H-1 now 0, S-2 open_need 5: both conditions fail for the next claim
    real = db.client().transact_write_items

    def shelter_only(**kwargs):
        try:
            return real(**kwargs)
        except ClientError as exc:
            exc.response["CancellationReasons"] = [{"Code": "None"}, {"Code": "ConditionalCheckFailed"}, {"Code": "None"}]
            raise

    monkeypatch.setattr(db.client(), "transact_write_items", shelter_only)
    status, data = api.claim(quantity=10)
    assert (status, data["error"]) == (409, "HUB_STOCK_EXHAUSTED")


def test_shelter_need_filled_offers_alternates_by_urgency(api):
    status, data = api.claim(hub_id="H-3", shelter_id="S-1", quantity=11)
    assert (status, data["error"]) == (409, "SHELTER_NEED_FILLED")
    assert [s["shelter_id"] for s in data["alternate_shelters"]] == ["S-2", "S-3"]
    assert api.hub("H-3")["available_qty"] == 25


@pytest.mark.parametrize("body,code", [
    ({"request_id": "nope", "hub_id": "H-1", "shelter_id": "S-1", "quantity": 1}, 400),
    ({"request_id": str(uuid.uuid4()), "hub_id": "H-1", "shelter_id": "S-1", "quantity": 0}, 400),
    ({"request_id": str(uuid.uuid4()), "hub_id": "H-1", "shelter_id": "S-1", "quantity": True}, 400),
    ({"request_id": str(uuid.uuid4()), "hub_id": "H-1", "shelter_id": "S-1", "quantity": "3"}, 400),
    ({"request_id": str(uuid.uuid4()), "hub_id": "H-9", "shelter_id": "S-1", "quantity": 1}, 404),
    ({"request_id": str(uuid.uuid4()), "hub_id": "H-1", "shelter_id": "S-9", "quantity": 1}, 404),
])
def test_claim_validation(api, body, code):
    assert api.call("POST /claims", VOL, body)[0] == code


def test_bad_json_is_400(api):
    import app
    event = {"routeKey": "POST /claims", "body": "{nope",
             "requestContext": {"authorizer": {"jwt": {"claims": VOL}}}}
    assert app.handler(event, None)["statusCode"] == 400


def test_transaction_conflict_is_retried(api, monkeypatch):
    real = db.client().transact_write_items
    calls = {"n": 0}

    def flaky(**kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise ClientError({"Error": {"Code": "TransactionCanceledException", "Message": "conflict"},
                               "CancellationReasons": [{"Code": "TransactionConflict"}, {"Code": "None"}, {"Code": "None"}]},
                              "TransactWriteItems")
        return real(**kwargs)

    monkeypatch.setattr(db.client(), "transact_write_items", flaky)
    status, data = api.claim()
    assert status == 200 and data["retries"] == 1
    assert api.hub("H-1")["available_qty"] == 10


# ---------- status transitions ----------

def test_start_then_deliver(api, clk):
    claim = api.claim()[1]["claim"]
    status, data = api.status(claim["claim_id"], "IN_TRANSIT")
    assert status == 200 and data["claim"]["status"] == "IN_TRANSIT" and "expires_at" not in data["claim"]
    assert not schedule_exists(claim["schedule_name"])
    clk.advance(600)  # no lease once on the road
    status, data = api.status(claim["claim_id"], "DELIVERED")
    assert status == 200 and data["claim"]["status"] == "DELIVERED"
    s2 = api.shelter("S-2")
    assert (s2["reserved_qty"], s2["delivered_qty"], s2["open_need"]) == (10, 10, 15)
    assert api.hub("H-1")["available_qty"] == 10


@pytest.mark.parametrize("start_first", [False, True])
def test_cancel_restocks_hub_and_releases_need(api, start_first):
    claim = api.claim()[1]["claim"]
    if start_first:
        api.status(claim["claim_id"], "IN_TRANSIT")
    status, data = api.status(claim["claim_id"], "CANCELLED")
    assert status == 200 and data["claim"]["status"] == "CANCELLED"
    assert api.hub("H-1")["available_qty"] == 20
    s2 = api.shelter("S-2")
    assert (s2["reserved_qty"], s2["open_need"]) == (0, 25)
    assert not schedule_exists(claim["schedule_name"])


def test_cancel_after_need_shrank_keeps_open_need_invariant(api):
    claim = api.claim(quantity=10)[1]["claim"]
    api.call("PATCH /shelters/{shelter_id}", COORD, {"needed_qty": 4}, shelter_id="S-2")
    api.status(claim["claim_id"], "CANCELLED")
    s2 = api.shelter("S-2")
    assert (s2["needed_qty"], s2["reserved_qty"], s2["open_need"]) == (4, 0, 4)  # not 0 + 10


@pytest.mark.parametrize("path,code", [(["DELIVERED"], "INVALID_TRANSITION"),
                                       (["IN_TRANSIT", "IN_TRANSIT"], "INVALID_TRANSITION"),
                                       (["CANCELLED", "IN_TRANSIT"], "INVALID_TRANSITION")])
def test_invalid_transitions(api, path, code):
    claim_id = api.claim()[1]["claim"]["claim_id"]
    for step in path[:-1]:
        assert api.status(claim_id, step)[0] == 200
    status, data = api.status(claim_id, path[-1])
    assert (status, data["error"]) == (409, code)


def test_only_owner_or_coordinator_can_update(api):
    claim_id = api.claim()[1]["claim"]["claim_id"]
    assert api.status(claim_id, "IN_TRANSIT", who=VOL2)[0] == 403
    assert api.status(claim_id, "IN_TRANSIT", who=COORD)[0] == 200


def test_unknown_status_and_claim(api):
    assert api.status(str(uuid.uuid4()), "IN_TRANSIT")[0] == 404
    claim_id = api.claim()[1]["claim"]["claim_id"]
    assert api.status(claim_id, "EXPIRED")[0] == 400


# ---------- lease expiry ----------

def test_board_lazily_expires_overdue_lease(api, clk):
    claim = api.claim()[1]["claim"]
    clk.advance(89)
    assert api.board()["claims"][0]["status"] == "CLAIMED"
    clk.advance(1)
    board = api.board()
    assert board["claims"][0]["status"] == "EXPIRED"
    assert board["hubs"][0]["available_qty"] == 20
    assert not schedule_exists(claim["schedule_name"])


def test_scheduler_handler_expires_lease(api, clk):
    claim = api.claim()[1]["claim"]
    clk.advance(91)
    assert expire_handler.handler({"claim_id": claim["claim_id"]}, None)["expired"] is True
    assert expire_handler.handler({"claim_id": claim["claim_id"]}, None)["expired"] is False
    assert db.get(db.CLAIMS, "claim_id", claim["claim_id"])["status"] == "EXPIRED"


def test_scheduler_handler_is_noop_once_on_the_road(api, clk):
    claim = api.claim()[1]["claim"]
    api.status(claim["claim_id"], "IN_TRANSIT")
    clk.advance(200)
    assert expire_handler.handler({"claim_id": claim["claim_id"]}, None)["expired"] is False
    assert api.hub("H-1")["available_qty"] == 10


def test_scheduler_handler_never_expires_early(api, clk):
    claim = api.claim()[1]["claim"]
    clk.advance(30)
    assert expire_handler.handler({"claim_id": claim["claim_id"]}, None)["expired"] is False
    assert expire_handler.handler({"claim_id": "missing"}, None)["expired"] is False


def test_start_after_lease_ran_out_is_rejected(api, clk):
    claim = api.claim()[1]["claim"]
    clk.advance(120)
    status, data = api.status(claim["claim_id"], "IN_TRANSIT")
    assert (status, data["error"]) == (409, "LEASE_EXPIRED")
    assert api.hub("H-1")["available_qty"] == 20


def test_expired_stock_can_be_claimed_again(api, clk):
    for _ in range(2):
        api.claim(quantity=10)
    assert api.claim(quantity=10)[0] == 409
    clk.advance(91)
    assert api.claim(quantity=10)[0] == 200


# ---------- coordinator ----------

def test_restock(api):
    status, data = api.call("POST /hubs/{hub_id}/restock", COORD, {"quantity": 30}, hub_id="H-1")
    assert status == 200 and data["hub"]["available_qty"] == 50
    assert api.call("POST /hubs/{hub_id}/restock", COORD, {"quantity": 30}, hub_id="H-9")[0] == 404
    assert api.call("POST /hubs/{hub_id}/restock", COORD, {"quantity": -1}, hub_id="H-1")[0] == 400


def test_raise_need(api):
    api.claim(quantity=10)
    status, data = api.call("PATCH /shelters/{shelter_id}", COORD, {"needed_qty": 40}, shelter_id="S-2")
    assert status == 200 and data["reroute_required"] is False
    assert (data["shelter"]["needed_qty"], data["shelter"]["open_need"]) == (40, 30)


def test_shrink_below_reserved_requires_reroute(api):
    a = api.claim(hub_id="H-1", shelter_id="S-2", quantity=10)[1]["claim"]
    b = api.claim(hub_id="H-3", shelter_id="S-2", quantity=8)[1]["claim"]
    api.status(b["claim_id"], "IN_TRANSIT")
    status, data = api.call("PATCH /shelters/{shelter_id}", COORD, {"needed_qty": 5}, shelter_id="S-2")
    assert status == 200 and data["reroute_required"] is True and data["shortfall"] == 13
    assert data["shelter"]["open_need"] == 0
    assert {c["claim_id"] for c in data["affected_claims"]} == {a["claim_id"], b["claim_id"]}
    # Highest open need first (S-3: 15, S-1: 10), then distance.
    assert [s["shelter_id"] for s in data["recommended_shelters"]] == ["S-3", "S-1"]


def test_update_shelter_retries_when_reserved_changes(api, monkeypatch):
    """A claim lands between update_shelter's read and write: the guard fails, it re-reads, retries."""
    real, raced, builds = db.transact, [], []

    def racing(build, op):
        if op != "update_shelter":
            return real(build, op)

        def build_then_race():
            built = build()
            builds.append(1)
            if not raced:
                raced.append(api.claim(hub_id="H-2", shelter_id="S-1", quantity=3)[0])
            return built
        return real(build_then_race, op)

    monkeypatch.setattr(db, "transact", racing)
    status, data = api.call("PATCH /shelters/{shelter_id}", COORD, {"needed_qty": 8}, shelter_id="S-1")
    assert status == 200 and raced == [200] and len(builds) == 2
    s1 = data["shelter"]
    assert (s1["needed_qty"], s1["reserved_qty"], s1["open_need"]) == (8, 3, 5)


def test_validation_on_coordinator_routes(api):
    assert api.call("PATCH /shelters/{shelter_id}", COORD, {"needed_qty": -1}, shelter_id="S-1")[0] == 400
    assert api.call("PATCH /shelters/{shelter_id}", COORD, {"needed_qty": 3}, shelter_id="S-9")[0] == 404


# ---------- reroute ----------

def test_reroute_moves_reservation_and_recomputes_old_open_need(api):
    claim = api.claim(hub_id="H-1", shelter_id="S-2", quantity=10)[1]["claim"]
    api.call("PATCH /shelters/{shelter_id}", COORD, {"needed_qty": 4}, shelter_id="S-2")
    status, data = api.call("POST /claims/{claim_id}/reroute", COORD, {"new_shelter_id": "S-3"},
                            claim_id=claim["claim_id"])
    assert status == 200 and data["claim"]["shelter_id"] == "S-3" and data["claim"]["status"] == "CLAIMED"
    s2, s3 = api.shelter("S-2"), api.shelter("S-3")
    assert (s2["reserved_qty"], s2["open_need"]) == (0, 4)
    assert (s3["reserved_qty"], s3["open_need"]) == (10, 5)


def test_reroute_in_transit_claim(api):
    claim = api.claim(hub_id="H-3", shelter_id="S-3", quantity=5)[1]["claim"]
    api.status(claim["claim_id"], "IN_TRANSIT")
    status, data = api.call("POST /claims/{claim_id}/reroute", COORD, {"new_shelter_id": "S-1"},
                            claim_id=claim["claim_id"])
    assert status == 200 and data["claim"]["status"] == "IN_TRANSIT"
    assert api.shelter("S-1")["open_need"] == 5


def test_reroute_target_need_filled(api):
    claim = api.claim(hub_id="H-3", shelter_id="S-2", quantity=11)[1]["claim"]
    status, data = api.call("POST /claims/{claim_id}/reroute", COORD, {"new_shelter_id": "S-1"},
                            claim_id=claim["claim_id"])
    assert (status, data["error"]) == (409, "TARGET_NEED_FILLED")
    assert api.shelter("S-2")["reserved_qty"] == 11


def test_reroute_terminal_or_same_or_unknown(api):
    claim_id = api.claim()[1]["claim"]["claim_id"]
    reroute = lambda target: api.call("POST /claims/{claim_id}/reroute", COORD, {"new_shelter_id": target},
                                      claim_id=claim_id)
    assert reroute("S-2")[0] == 400
    assert reroute("S-9")[0] == 404
    api.status(claim_id, "CANCELLED")
    assert reroute("S-1")[1]["error"] == "CLAIM_STATE_CHANGED"


def test_unknown_route(api):
    assert api.call("DELETE /board")[0] == 404
