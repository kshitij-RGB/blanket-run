"""WebSocketFunction: $connect / $disconnect / $default for the live-push WebSocket API.

The socket is a doorbell: it only ever carries "board changed" notices, never board data. Clients
re-fetch GET /board through the Cognito-protected HTTP API, so an unauthenticated socket leaks nothing.
"""

import tracing  # noqa: F401  (first: patches botocore for X-Ray)

import json
import os

import clock
import db
import metrics

CONNECTIONS = os.environ.get("CONNECTIONS_TABLE", "Connections")
CONNECTION_TTL_SECONDS = 2 * 3600  # API Gateway closes sockets after 2 h anyway


def handler(event, context):
    metrics.cold_start("ws")
    ctx = event["requestContext"]
    route, connection_id = ctx["routeKey"], ctx["connectionId"]
    if route == "$connect":
        now = int(clock.now())
        db.client().put_item(TableName=CONNECTIONS, Item=db.item(
            {"connection_id": connection_id, "connected_at": now, "ttl": now + CONNECTION_TTL_SECONDS}))
    elif route == "$disconnect":
        db.client().delete_item(TableName=CONNECTIONS, Key={"connection_id": db.ser(connection_id)})
    print(json.dumps({"msg": "ws", "route": route, "connection_id": connection_id}))
    return {"statusCode": 200}
