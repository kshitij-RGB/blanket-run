"""DynamoDB access: clients, (de)serialisation, scans and a retrying TransactWriteItems."""

import json
import os
import random
import time
from decimal import Decimal
from functools import cache

import boto3
from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
from botocore.config import Config
from botocore.exceptions import ClientError

HUBS = os.environ.get("HUBS_TABLE", "Hubs")
SHELTERS = os.environ.get("SHELTERS_TABLE", "Shelters")
CLAIMS = os.environ.get("CLAIMS_TABLE", "Claims")
SHELTER_STATUS_INDEX = "ShelterStatusIndex"

MAX_ATTEMPTS = 8
_ser = TypeSerializer()
_de = TypeDeserializer()


@cache
def client():
    return boto3.client("dynamodb", config=Config(retries={"mode": "standard"}))


def _to_wire(value):
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, dict):
        return {k: _to_wire(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_to_wire(v) for v in value]
    return value


def _from_wire(value):
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {k: _from_wire(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_from_wire(v) for v in value]
    return value


def ser(value):
    return _ser.serialize(_to_wire(value))


def item(attrs):
    return {k: ser(v) for k, v in attrs.items()}


def plain(raw):
    return {k: _from_wire(_de.deserialize(v)) for k, v in raw.items()}


def vals(**kw):
    return {f":{k}": ser(v) for k, v in kw.items()}


def get(table, key_name, key_value):
    resp = client().get_item(TableName=table, Key={key_name: ser(key_value)}, ConsistentRead=True)
    return plain(resp["Item"]) if "Item" in resp else None


def scan(table):
    out, kwargs = [], {"TableName": table, "ConsistentRead": True}
    while True:
        resp = client().scan(**kwargs)
        out.extend(plain(i) for i in resp["Items"])
        if "LastEvaluatedKey" not in resp:
            return out
        kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]


def query_shelter_claims(shelter_id, status):
    out, kwargs = [], {
        "TableName": CLAIMS,
        "IndexName": SHELTER_STATUS_INDEX,
        "KeyConditionExpression": "shelter_id = :s AND #st = :st",
        "ExpressionAttributeNames": {"#st": "status"},
        "ExpressionAttributeValues": vals(s=shelter_id, st=status),
    }
    while True:
        resp = client().query(**kwargs)
        out.extend(plain(i) for i in resp["Items"])
        if "LastEvaluatedKey" not in resp:
            return out
        kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]


def replace_all(table, key_name, items):
    """Delete every item in `table`, then write `items`. Demo reset only."""
    deletes = [{"DeleteRequest": {"Key": {key_name: ser(i[key_name])}}} for i in scan(table)]
    puts = [{"PutRequest": {"Item": item(i)}} for i in items]
    # Separate phases: a batch may not touch the same key twice.
    for requests in (deletes, puts):
        for start in range(0, len(requests), 25):
            batch = {table: requests[start : start + 25]}
            while batch:
                batch = client().batch_write_item(RequestItems=batch).get("UnprocessedItems") or None


class TxCancelled(Exception):
    """A transaction was cancelled for a non-retryable reason. `codes[i]` is item i's reason."""

    def __init__(self, codes, retries=0):
        super().__init__(f"transaction cancelled: {codes}")
        self.codes = codes
        self.retries = retries  # TransactionConflict/guard retries taken before the final cancellation

    def failed(self, index):
        return self.codes[index] == "ConditionalCheckFailed"


class ConflictExhausted(Exception):
    pass


def transact(build, op):
    """Run TransactWriteItems with jittered retry.

    `build()` returns (items, retryable): the transact items, rebuilt from fresh reads on every
    attempt, and the indexes whose ConditionalCheckFailed means "optimistic-concurrency guard
    lost a race, re-read and retry". TransactionConflict on any item is always retried.
    Returns the number of retries taken.
    """
    conflicts = 0
    for attempt in range(MAX_ATTEMPTS):
        items, retryable = build()
        try:
            client().transact_write_items(TransactItems=items)
            if attempt:
                emit_metric(op, conflicts, attempt)
            return attempt
        except ClientError as exc:
            if exc.response["Error"]["Code"] != "TransactionCanceledException":
                raise
            codes = [r.get("Code", "None") for r in exc.response.get("CancellationReasons", [])]
            conflict = "TransactionConflict" in codes
            guard_lost = any(codes[i] == "ConditionalCheckFailed" for i in retryable if i < len(codes))
            other_ccf = any(
                c == "ConditionalCheckFailed" and i not in retryable for i, c in enumerate(codes)
            )
            if other_ccf or not (conflict or guard_lost):
                raise TxCancelled(codes, attempt) from exc
            conflicts += conflict
            time.sleep(random.uniform(0, min(0.4, 0.025 * 2**attempt)))
    emit_metric(op, conflicts, MAX_ATTEMPTS)
    raise ConflictExhausted(op)


def emit_metric(op, conflicts, retries):
    """CloudWatch Embedded Metric Format: one log line becomes two custom metrics."""
    print(
        json.dumps(
            {
                "_aws": {
                    "Timestamp": int(time.time() * 1000),
                    "CloudWatchMetrics": [
                        {
                            "Namespace": "BlanketRun",
                            "Dimensions": [["Operation"]],
                            "Metrics": [
                                {"Name": "TransactionConflicts", "Unit": "Count"},
                                {"Name": "TransactionRetries", "Unit": "Count"},
                            ],
                        }
                    ],
                },
                "Operation": op,
                "TransactionConflicts": conflicts,
                "TransactionRetries": retries,
            }
        )
    )
