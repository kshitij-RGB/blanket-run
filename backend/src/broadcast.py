"""BroadcastFunction: DynamoDB Streams (Hubs, Shelters, Claims) -> push "board_changed" to every socket."""

import tracing  # noqa: F401  (first: patches botocore for X-Ray)

import json
import os
from concurrent.futures import ThreadPoolExecutor
from functools import cache

import boto3

import clock
import db
import metrics
from ws_handler import CONNECTIONS


@cache
def management():
    return boto3.client("apigatewaymanagementapi", endpoint_url=os.environ["WS_ENDPOINT"])


def handler(event, context):
    metrics.cold_start("broadcast")
    tables = sorted({r["eventSourceARN"].split("/")[1] for r in event.get("Records", [])})
    message = json.dumps({"type": "board_changed", "tables": tables, "at": round(clock.now(), 3)}).encode()
    connections = [c["connection_id"] for c in db.scan(CONNECTIONS)]

    def push(connection_id):
        try:
            management().post_to_connection(ConnectionId=connection_id, Data=message)
            return "sent"
        except management().exceptions.GoneException:
            db.client().delete_item(TableName=CONNECTIONS, Key={"connection_id": db.ser(connection_id)})
            return "gone"

    with ThreadPoolExecutor(max_workers=16) as pool:
        results = list(pool.map(push, connections))
    summary = {"records": len(event.get("Records", [])), "tables": tables,
               "sent": results.count("sent"), "gone": results.count("gone")}
    print(json.dumps({"msg": "broadcast", **summary}))
    return summary
