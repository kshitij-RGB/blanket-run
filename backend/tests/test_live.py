"""Live push: connection bookkeeping and stream -> broadcast fan-out."""

import os

import boto3
import pytest
from botocore.exceptions import ClientError
from moto import mock_aws

import broadcast
import db
import ws_handler

os.environ.setdefault("WS_ENDPOINT", "https://example.execute-api.ap-south-1.amazonaws.com/live")


@pytest.fixture
def conns(clk):
    with mock_aws():
        db.client.cache_clear()
        broadcast.management.cache_clear()
        boto3.client("dynamodb").create_table(
            TableName=ws_handler.CONNECTIONS, BillingMode="PAY_PER_REQUEST",
            AttributeDefinitions=[{"AttributeName": "connection_id", "AttributeType": "S"}],
            KeySchema=[{"AttributeName": "connection_id", "KeyType": "HASH"}])
        yield
        db.client.cache_clear()
        broadcast.management.cache_clear()


def ws(route, cid):
    return ws_handler.handler({"requestContext": {"routeKey": route, "connectionId": cid}}, None)


def stream_event(*tables):
    arn = "arn:aws:dynamodb:ap-south-1:123456789012:table/{}/stream/2026-12-18T00:00:00.000"
    return {"Records": [{"eventSourceARN": arn.format(t)} for t in tables]}


def test_connect_and_disconnect(conns, clk):
    assert ws("$connect", "c1")["statusCode"] == 200
    item = db.get(ws_handler.CONNECTIONS, "connection_id", "c1")
    assert item["ttl"] == int(clk.t) + 7200
    ws("$disconnect", "c1")
    assert db.get(ws_handler.CONNECTIONS, "connection_id", "c1") is None


def test_broadcast_sends_doorbell_and_drops_gone_connections(conns, monkeypatch):
    for cid in ("alive", "gone"):
        ws("$connect", cid)
    sent = []
    client = broadcast.management()

    def post(ConnectionId, Data):
        if ConnectionId == "gone":
            raise client.exceptions.GoneException({"Error": {"Code": "GoneException", "Message": "gone"}}, "PostToConnection")
        sent.append((ConnectionId, Data))

    monkeypatch.setattr(client, "post_to_connection", post)
    summary = broadcast.handler(stream_event("Claims", "Hubs", "Claims"), None)
    assert summary == {"records": 3, "tables": ["Claims", "Hubs"], "sent": 1, "gone": 1}
    assert sent[0][0] == "alive" and b'"board_changed"' in sent[0][1] and b"hub_id" not in sent[0][1]
    assert db.get(ws_handler.CONNECTIONS, "connection_id", "gone") is None


def test_broadcast_with_no_connections(conns):
    assert broadcast.handler(stream_event("Hubs"), None)["sent"] == 0


def test_unexpected_post_error_is_raised(conns, monkeypatch):
    ws("$connect", "c1")
    def boom(**_):
        raise ClientError({"Error": {"Code": "LimitExceededException", "Message": "x"}}, "PostToConnection")
    monkeypatch.setattr(broadcast.management(), "post_to_connection", boom)
    with pytest.raises(ClientError):
        broadcast.handler(stream_event("Hubs"), None)
