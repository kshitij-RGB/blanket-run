import json
import os
import sys
import uuid
from pathlib import Path

import pytest

os.environ.update(
    AWS_ACCESS_KEY_ID="testing",
    AWS_SECRET_ACCESS_KEY="testing",
    AWS_SESSION_TOKEN="testing",
    AWS_DEFAULT_REGION="ap-south-1",
    HUBS_TABLE="Hubs",
    SHELTERS_TABLE="Shelters",
    CLAIMS_TABLE="Claims",
    LEASE_SECONDS="90",
    SCHEDULE_GROUP="blanket-run-test",
    EXPIRE_FUNCTION_ARN="arn:aws:lambda:ap-south-1:123456789012:function:expire",
    SCHEDULER_ROLE_ARN="arn:aws:iam::123456789012:role/scheduler",
    CONNECTIONS_TABLE="Connections",
    WS_ENDPOINT="https://example.execute-api.ap-south-1.amazonaws.com/live",
)
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import boto3  # noqa: E402
from moto import mock_aws  # noqa: E402

import app  # noqa: E402
import clock  # noqa: E402
import db  # noqa: E402
import expiry  # noqa: E402
import seed_data  # noqa: E402

COORD = {"sub": "sub-coord", "name": "Asha (coordinator)", "cognito:groups": "[coordinators]"}
VOL = {"sub": "sub-ravi", "name": "Ravi", "cognito:groups": "[volunteers]"}
VOL2 = {"sub": "sub-meena", "name": "Meena", "cognito:groups": "[volunteers]"}
NOBODY = {"sub": "sub-x", "name": "No Group"}


def _create_tables():
    ddb = boto3.client("dynamodb")
    for name, key in (("Hubs", "hub_id"), ("Shelters", "shelter_id")):
        ddb.create_table(
            TableName=name,
            BillingMode="PAY_PER_REQUEST",
            AttributeDefinitions=[{"AttributeName": key, "AttributeType": "S"}],
            KeySchema=[{"AttributeName": key, "KeyType": "HASH"}],
        )
    ddb.create_table(
        TableName="Claims",
        BillingMode="PAY_PER_REQUEST",
        AttributeDefinitions=[
            {"AttributeName": a, "AttributeType": "S"} for a in ("claim_id", "shelter_id", "status")
        ],
        KeySchema=[{"AttributeName": "claim_id", "KeyType": "HASH"}],
        GlobalSecondaryIndexes=[
            {
                "IndexName": "ShelterStatusIndex",
                "KeySchema": [
                    {"AttributeName": "shelter_id", "KeyType": "HASH"},
                    {"AttributeName": "status", "KeyType": "RANGE"},
                ],
                "Projection": {"ProjectionType": "ALL"},
            }
        ],
    )
    boto3.client("scheduler").create_schedule_group(Name="blanket-run-test")


class Api:
    def __init__(self):
        self.restocked = {h["hub_id"]: 0 for h in seed_data.HUBS}

    def call(self, route, who=VOL, body=None, **path):
        claims = None if who is None else who
        event = {
            "routeKey": route,
            "pathParameters": path or None,
            "body": None if body is None else json.dumps(body),
            "requestContext": {"authorizer": {"jwt": {"claims": claims}}} if claims else {},
        }
        resp = app.handler(event, None)
        data = json.loads(resp["body"])
        if route == "POST /hubs/{hub_id}/restock" and resp["statusCode"] == 200:
            self.restocked[path["hub_id"]] += body["quantity"]
        if route == "POST /admin/seed" and resp["statusCode"] == 200:
            self.restocked = dict.fromkeys(self.restocked, 0)
        return resp["statusCode"], data

    def board(self):
        status, data = self.call("GET /board")
        assert status == 200
        return data

    def hub(self, hub_id):
        return next(h for h in self.board()["hubs"] if h["hub_id"] == hub_id)

    def shelter(self, shelter_id):
        return next(s for s in self.board()["shelters"] if s["shelter_id"] == shelter_id)

    def claim(self, hub_id="H-1", shelter_id="S-2", quantity=10, who=VOL, request_id=None):
        body = {"request_id": request_id or str(uuid.uuid4()), "hub_id": hub_id,
                "shelter_id": shelter_id, "quantity": quantity}
        return self.call("POST /claims", who, body)

    def status(self, claim_id, status, who=VOL):
        return self.call("PATCH /claims/{claim_id}/status", who, {"status": status}, claim_id=claim_id)

    def assert_books(self):
        """Stock conserved; shelter counters match claims; open_need invariant holds."""
        hubs, shelters, claims = (db.scan(t) for t in (db.HUBS, db.SHELTERS, db.CLAIMS))
        seeded = {h["hub_id"]: h["available_qty"] for h in seed_data.HUBS}
        committed = [c for c in claims if c["status"] in ("CLAIMED", "IN_TRANSIT", "DELIVERED")]
        for h in hubs:
            out = sum(c["quantity"] for c in committed if c["hub_id"] == h["hub_id"])
            assert h["available_qty"] >= 0
            assert h["available_qty"] + out == seeded[h["hub_id"]] + self.restocked[h["hub_id"]], h
        for s in shelters:
            mine = [c for c in committed if c["shelter_id"] == s["shelter_id"]]
            assert s["reserved_qty"] == sum(c["quantity"] for c in mine), s
            assert s["delivered_qty"] == sum(c["quantity"] for c in mine if c["status"] == "DELIVERED"), s
            assert s["open_need"] == max(0, s["needed_qty"] - s["reserved_qty"]), s
        for c in claims:
            assert ("expires_at" in c) == (c["status"] == "CLAIMED"), c


class FakeClock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += seconds


@pytest.fixture
def clk(monkeypatch):
    fake = FakeClock(1_800_000_000.0)
    monkeypatch.setattr(clock, "now", fake)
    return fake


@pytest.fixture
def api(clk):
    with mock_aws():
        db.client.cache_clear()
        expiry.client.cache_clear()
        _create_tables()
        api = Api()
        assert api.call("POST /admin/seed", COORD)[0] == 200
        yield api
        api.assert_books()
        db.client.cache_clear()
        expiry.client.cache_clear()
